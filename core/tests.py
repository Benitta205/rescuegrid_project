from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from core.models import User, Coordinator, Volunteer, Disaster, Task, Skill
from core.views import auto_fill_disaster


class DisasterResolutionTestCase(TestCase):
    def setUp(self):
        self.client = Client()

        # Coordinator 1 (Owner)
        self.user1 = User.objects.create_user(
            username='coord1',
            email='coord1@example.com',
            password='password123',
            role='coordinator'
        )
        self.coordinator1 = Coordinator.objects.create(
            user=self.user1,
            full_name='Alice Coordinator',
            designation='Lead',
            area_assigned='Zone A',
            account_status='active'
        )

        # Coordinator 2 (Other coordinator)
        self.user2 = User.objects.create_user(
            username='coord2',
            email='coord2@example.com',
            password='password123',
            role='coordinator'
        )
        self.coordinator2 = Coordinator.objects.create(
            user=self.user2,
            full_name='Bob Coordinator',
            designation='Officer',
            area_assigned='Zone B',
            account_status='active'
        )

        # Volunteer user
        self.vol_user = User.objects.create_user(
            username='volunteer1',
            email='vol1@example.com',
            password='password123',
            role='volunteer'
        )
        self.volunteer = Volunteer.objects.create(
            user=self.vol_user,
            full_name='Charlie Volunteer',
            phone='1234567890',
            address='123 Street',
            latitude=10.0,
            longitude=10.0,
            status='available',
            is_verified=True
        )

        # Disaster created by Coordinator 1
        self.disaster = Disaster.objects.create(
            coordinator=self.coordinator1,
            disaster_type='flood',
            description='Severe river flood in Zone A',
            latitude=10.01,
            longitude=10.01,
            severity='high',
            status='active',
            required_volunteers=2,
            max_distance_km=15.0
        )

        # Create a pending task for the volunteer
        self.task = Task.objects.create(
            disaster=self.disaster,
            volunteer=self.volunteer,
            assigned_by=self.coordinator1,
            response='pending'
        )

    def test_owner_coordinator_can_resolve_disaster(self):
        """The coordinator who logged the disaster can mark it as resolved."""
        self.client.login(username='coord1', password='password123')
        url = reverse('resolve_disaster', args=[self.disaster.id])
        response = self.client.post(url, {'next': reverse('coordinator_dashboard')}, follow=True)

        self.assertEqual(response.status_code, 200)
        self.disaster.refresh_from_db()
        self.assertEqual(self.disaster.status, 'resolved')
        self.assertIsNotNone(self.disaster.resolved_at)

        # Verify that pending tasks are expired
        self.task.refresh_from_db()
        self.assertEqual(self.task.response, 'expired')

    def test_different_coordinator_cannot_resolve_disaster(self):
        """A different coordinator cannot mark another coordinator's disaster as resolved."""
        self.client.login(username='coord2', password='password123')
        url = reverse('resolve_disaster', args=[self.disaster.id])
        response = self.client.post(url, follow=True)

        self.assertEqual(response.status_code, 200)
        self.disaster.refresh_from_db()
        self.assertEqual(self.disaster.status, 'active')
        self.assertIsNone(self.disaster.resolved_at)

        # Verify permission error message was flashed
        messages = list(response.context['messages'])
        self.assertTrue(any("Only the coordinator who logged this disaster" in m.message for m in messages))

    def test_non_coordinator_cannot_resolve_disaster(self):
        """A volunteer cannot resolve a disaster."""
        self.client.login(username='volunteer1', password='password123')
        url = reverse('resolve_disaster', args=[self.disaster.id])
        response = self.client.post(url, follow=True)

        self.disaster.refresh_from_db()
        self.assertEqual(self.disaster.status, 'active')

    def test_unauthenticated_user_redirected_to_login(self):
        """Unauthenticated user is redirected to login."""
        url = reverse('resolve_disaster', args=[self.disaster.id])
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_get_request_to_resolve_is_rejected(self):
        """GET request to resolve endpoint is rejected."""
        self.client.login(username='coord1', password='password123')
        url = reverse('resolve_disaster', args=[self.disaster.id])
        response = self.client.get(url, follow=True)

        self.disaster.refresh_from_db()
        self.assertEqual(self.disaster.status, 'active')
        messages = list(response.context['messages'])
        self.assertTrue(any("Invalid request method" in m.message for m in messages))

    def test_auto_fill_ignores_resolved_disaster(self):
        """Auto fill should never assign volunteers to a resolved disaster."""
        self.disaster.status = 'resolved'
        self.disaster.save()

        assigned = auto_fill_disaster(self.disaster)
        self.assertEqual(assigned, [])

    def test_incident_detail_context_and_buttons(self):
        """Incident detail page shows resolve button for owner and flags resolved state."""
        # Check as owner
        self.client.login(username='coord1', password='password123')
        url = reverse('incident_detail', args=[self.disaster.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['is_coordinator_owner'])
        self.assertContains(response, 'Mark as Resolved')

        # Check as non-owner coordinator
        self.client.login(username='coord2', password='password123')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['is_coordinator_owner'])
        self.assertNotContains(response, 'Mark as Resolved')

    def test_task_creation_sends_sms_and_skips_email(self):
        """When a task is auto-filled, notification is dispatched via SMS and email is skipped."""
        from django.core import mail
        mail.outbox = []

        # Create new active disaster needing 1 volunteer
        new_disaster = Disaster.objects.create(
            coordinator=self.coordinator1,
            disaster_type='storm',
            description='Storm warning in Zone A',
            latitude=10.01,
            longitude=10.01,
            severity='medium',
            status='active',
            required_volunteers=1,
            max_distance_km=15.0
        )

        assigned = auto_fill_disaster(new_disaster)
        self.assertEqual(len(assigned), 1)

        task = new_disaster.tasks.first()
        self.assertIsNotNone(task)
        self.assertEqual(task.notified_via, 'SMS')

        # Verify email was NOT sent
        self.assertEqual(len(mail.outbox), 0)

    def test_manual_assign_sends_sms_and_skips_email(self):
        """When volunteer is manually assigned, SMS is dispatched and email is skipped."""
        from django.core import mail
        mail.outbox = []

        self.client.login(username='coord1', password='password123')
        url = reverse('incident_detail', args=[self.disaster.id])
        response = self.client.post(url, {'assign_volunteer': self.volunteer.id}, follow=True)
        self.assertEqual(response.status_code, 200)

        latest_task = self.disaster.tasks.order_by('-assigned_at').first()
        self.assertEqual(latest_task.notified_via, 'SMS')
        self.assertEqual(len(mail.outbox), 0)

    def test_volunteer_dashboard_shows_sms_notification(self):
        """Volunteer dashboard displays SMS notification information."""
        self.task.notified_via = 'SMS'
        self.task.save()
        self.client.login(username='volunteer1', password='password123')
        url = reverse('volunteer_dashboard')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Notified via SMS')
        self.assertContains(response, self.volunteer.phone)


class PostDisasterAnalysisTestCase(TestCase):
    def setUp(self):
        self.client = Client()

        # Create Admin
        self.admin_user = User.objects.create_user(
            username='superadmin',
            email='admin@example.com',
            password='password123',
            role='admin'
        )

        # Create Coordinators in different areas
        self.coord_user_a = User.objects.create_user(
            username='coord_aluva',
            email='aluva@example.com',
            password='password123',
            role='coordinator'
        )
        self.coordinator_a = Coordinator.objects.create(
            user=self.coord_user_a,
            full_name='Officer Aluva',
            designation='Lead',
            area_assigned='Aluva',
            account_status='active'
        )

        self.coord_user_b = User.objects.create_user(
            username='coord_kochi',
            email='kochi@example.com',
            password='password123',
            role='coordinator'
        )
        self.coordinator_b = Coordinator.objects.create(
            user=self.coord_user_b,
            full_name='Officer Kochi',
            designation='Lead',
            area_assigned='Kochi',
            account_status='active'
        )

        # Skills
        self.skill_first_aid = Skill.objects.create(name='First Aid')
        self.skill_boat = Skill.objects.create(name='Boat Handling')
        self.skill_medical = Skill.objects.create(name='Advanced Trauma Care')

        # Volunteer 1 with First Aid
        self.vol_user_1 = User.objects.create_user(
            username='vol1_analysis',
            email='v1@example.com',
            password='password123',
            role='volunteer'
        )
        self.vol_1 = Volunteer.objects.create(
            user=self.vol_user_1,
            full_name='Volunteer One',
            phone='9990001111',
            address='Aluva Town',
            latitude=10.1,
            longitude=76.3,
            status='available',
            is_verified=True
        )
        self.vol_1.skills.add(self.skill_first_aid)

        # Disaster 1: Flood in Aluva (Resolved)
        self.disaster_1 = Disaster.objects.create(
            coordinator=self.coordinator_a,
            disaster_type='flood',
            description='River overflowing in Aluva',
            latitude=10.11,
            longitude=76.35,
            severity='high',
            status='resolved',
            required_volunteers=2,
            resolved_at=timezone.now()
        )
        self.disaster_1.required_skills.add(self.skill_first_aid)

        # Disaster 2: Landslide in Aluva (Active - makes Aluva a repeat hotspot!)
        self.disaster_2 = Disaster.objects.create(
            coordinator=self.coordinator_a,
            disaster_type='landslide',
            description='Hill slope slide in Aluva',
            latitude=10.12,
            longitude=76.36,
            severity='medium',
            status='active',
            required_volunteers=1
        )
        # Demands Medical skill which NO volunteer has -> triggers Critical Shortage
        self.disaster_2.required_skills.add(self.skill_medical)

        # Disaster 3: Storm in Kochi (Active)
        self.disaster_3 = Disaster.objects.create(
            coordinator=self.coordinator_b,
            disaster_type='storm',
            description='Coastal squall in Kochi',
            latitude=9.93,
            longitude=76.26,
            severity='low',
            status='active',
            required_volunteers=1
        )

        # Tasks for Disaster 1
        Task.objects.create(
            disaster=self.disaster_1,
            volunteer=self.vol_1,
            assigned_by=self.coordinator_a,
            response='accepted',
            responded_at=timezone.now()
        )
        # Expired task
        Task.objects.create(
            disaster=self.disaster_1,
            volunteer=self.vol_1,
            assigned_by=self.coordinator_a,
            response='expired',
            responded_at=timezone.now()
        )

    def test_post_disaster_analysis_analytics_engine(self):
        """Test calculation of area hotspots, volunteer coordination, and skill shortages."""
        from core.analytics import get_post_disaster_analysis

        data = get_post_disaster_analysis()

        # Check total counts
        self.assertEqual(data['total_disasters_count'], 3)
        self.assertEqual(data['resolved_count'], 1)
        self.assertEqual(data['active_count'], 2)

        # Check Area Hotspots
        areas = {a['area_name']: a for a in data['areas_list']}
        self.assertIn('Aluva', areas)
        self.assertIn('Kochi', areas)

        aluva_data = areas['Aluva']
        self.assertEqual(aluva_data['total_incidents'], 2)
        self.assertTrue(aluva_data['is_repeat_hotspot'])
        self.assertEqual(data['repeat_hotspots_count'], 1)

        kochi_data = areas['Kochi']
        self.assertEqual(kochi_data['total_incidents'], 1)
        self.assertFalse(kochi_data['is_repeat_hotspot'])

        # Check Volunteer Coordination
        coord = data['coordination_metrics']
        self.assertEqual(coord['total_tasks'], 2)
        self.assertEqual(coord['accepted_tasks'], 1)
        self.assertEqual(coord['expired_tasks'], 1)
        self.assertEqual(coord['acceptance_rate'], 50.0)

        # Check Skill Shortages
        skills_dict = {s['skill_name']: s for s in data['skill_analysis_list']}
        self.assertIn('Advanced Trauma Care', skills_dict)
        trauma_skill = skills_dict['Advanced Trauma Care']
        self.assertEqual(trauma_skill['times_demanded'], 1)
        self.assertEqual(trauma_skill['available_supply'], 0)
        self.assertEqual(trauma_skill['status_label'], 'Critical Shortage')
        self.assertGreater(data['total_shortages_detected'], 0)

    def test_admin_dashboard_renders_analysis_section(self):
        """Admin dashboard displays the Post-Disaster Analysis section with key stats."""
        self.client.login(username='superadmin', password='password123')
        url = reverse('admin_dashboard')
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Post-Disaster Analysis')
        self.assertContains(response, 'Area Hotspots')
        self.assertContains(response, 'Volunteer Response Funnel')
        self.assertContains(response, 'Skill Shortage')
        self.assertContains(response, 'Aluva')
        self.assertContains(response, 'Repeat Hotspot')

    def test_dedicated_analysis_page_and_filtering(self):
        """Dedicated analysis page supports filtering by status, type, and area."""
        self.client.login(username='superadmin', password='password123')
        url = reverse('admin_post_disaster_analysis')

        # Test default load
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Post-Disaster Analysis')

        # Test filtering by status=resolved
        response_resolved = self.client.get(url, {'status': 'resolved'})
        self.assertEqual(response_resolved.status_code, 200)
        self.assertEqual(response_resolved.context['analysis']['total_disasters_count'], 1)

        # Test filtering by type=flood
        response_flood = self.client.get(url, {'type': 'flood'})
        self.assertEqual(response_flood.status_code, 200)
        self.assertEqual(response_flood.context['analysis']['total_disasters_count'], 1)

        # Test filtering by area=Aluva
        response_aluva = self.client.get(url, {'area': 'Aluva'})
        self.assertEqual(response_aluva.status_code, 200)
        self.assertEqual(response_aluva.context['analysis']['total_disasters_count'], 2)

    def test_unauthenticated_cannot_access_analysis(self):
        """Unauthenticated user is redirected to login from analysis page."""
        url = reverse('admin_post_disaster_analysis')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)


class LoginAndRoleProtectionTestCase(TestCase):
    def setUp(self):
        self.client = Client()

        # Volunteer
        self.vol_user = User.objects.create_user(
            username='vol_test',
            email='vol_test@example.com',
            password='Password123!',
            role='volunteer'
        )
        self.volunteer = Volunteer.objects.create(
            user=self.vol_user,
            full_name='Test Volunteer',
            phone='9876543210',
            address='Station Road',
            status='available',
            is_verified=True
        )

        # Inactive Volunteer
        self.inactive_vol_user = User.objects.create_user(
            username='inactive_vol',
            email='inactive@example.com',
            password='Password123!',
            role='volunteer',
            is_active=False
        )

        # Coordinator
        self.coord_user = User.objects.create_user(
            username='coord_test',
            email='coord_test@example.com',
            password='Password123!',
            role='coordinator'
        )
        self.coordinator = Coordinator.objects.create(
            user=self.coord_user,
            full_name='Test Coordinator',
            designation='Zone Lead',
            area_assigned='Central District',
            account_status='active'
        )

        # Super Admin
        self.admin_user = User.objects.create_user(
            username='admin_test',
            email='admin_test@example.com',
            password='Password123!',
            role='admin',
            is_staff=True,
            is_superuser=True
        )

    def test_login_page_renders_single_form_without_role_tabs_and_no_admin_option(self):
        """Login page has a single form, no role tabs, and no system administrator option."""
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '?role=volunteer')
        self.assertNotContains(response, '?role=coordinator')
        self.assertNotContains(response, '?role=admin')
        self.assertNotContains(response, 'System Administrator')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')

    def test_homepage_has_separate_admin_login_button(self):
        """Homepage features a separate Admin Login button."""
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Admin Login')
        self.assertContains(response, reverse('admin_login'))

    def test_volunteer_login_redirects_to_volunteer_dashboard(self):
        """Logging in as volunteer redirects to volunteer dashboard."""
        response = self.client.post(reverse('login'), {
            'username': 'vol_test',
            'password': 'Password123!'
        })
        self.assertRedirects(response, reverse('volunteer_dashboard'))

    def test_volunteer_login_with_email_redirects_to_volunteer_dashboard(self):
        """Logging in using volunteer email redirects to volunteer dashboard."""
        response = self.client.post(reverse('login'), {
            'username': 'vol_test@example.com',
            'password': 'Password123!'
        })
        self.assertRedirects(response, reverse('volunteer_dashboard'))

    def test_coordinator_login_redirects_to_coordinator_dashboard(self):
        """Logging in as coordinator redirects to coordinator dashboard."""
        response = self.client.post(reverse('login'), {
            'username': 'coord_test',
            'password': 'Password123!'
        })
        self.assertRedirects(response, reverse('coordinator_dashboard'))

    def test_coordinator_login_with_email_redirects_to_coordinator_dashboard(self):
        """Logging in using coordinator email redirects to coordinator dashboard."""
        response = self.client.post(reverse('login'), {
            'username': 'coord_test@example.com',
            'password': 'Password123!'
        })
        self.assertRedirects(response, reverse('coordinator_dashboard'))

    def test_invalid_credentials_shows_only_generic_error(self):
        """Wrong username or password displays only generic 'Invalid username or password'."""
        response = self.client.post(reverse('login'), {
            'username': 'vol_test',
            'password': 'WrongPassword!'
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        messages = list(response.context['messages'])
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].message, 'Invalid username or password.')

    def test_inactive_user_shows_only_generic_error(self):
        """Inactive accounts display only generic 'Invalid username or password' error without status leak."""
        response = self.client.post(reverse('login'), {
            'username': 'inactive_vol',
            'password': 'Password123!'
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        messages = list(response.context['messages'])
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].message, 'Invalid username or password.')
        self.assertNotContains(response, 'deactivated or inactive')
        self.assertNotContains(response, 'pending setup')

    def test_role_enforcement_for_volunteer_views(self):
        """Coordinators and Admins cannot access volunteer-only views."""
        # Coordinator attempts volunteer dashboard
        self.client.login(username='coord_test', password='Password123!')
        response = self.client.get(reverse('volunteer_dashboard'))
        self.assertEqual(response.status_code, 403)

        # Admin attempts volunteer dashboard
        self.client.login(username='admin_test', password='Password123!')
        response = self.client.get(reverse('volunteer_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_role_enforcement_for_coordinator_views(self):
        """Volunteers and Admins cannot access coordinator-only views."""
        # Volunteer attempts coordinator dashboard and log disaster
        self.client.login(username='vol_test', password='Password123!')
        response = self.client.get(reverse('coordinator_dashboard'))
        self.assertEqual(response.status_code, 403)

        response = self.client.get(reverse('log_disaster'))
        self.assertEqual(response.status_code, 403)

        # Admin attempts coordinator dashboard
        self.client.login(username='admin_test', password='Password123!')
        response = self.client.get(reverse('coordinator_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_role_enforcement_for_admin_views(self):
        """Volunteers and Coordinators cannot access admin views."""
        admin_urls = [
            reverse('admin_dashboard'),
            reverse('admin_post_disaster_analysis'),
            reverse('admin_coordinators'),
            reverse('admin_volunteers'),
            reverse('admin_disaster_oversight'),
        ]

        # Volunteer attempts admin views
        self.client.login(username='vol_test', password='Password123!')
        for url in admin_urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 403, f"Volunteer was not blocked on {url}")

        # Coordinator attempts admin views
        self.client.login(username='coord_test', password='Password123!')
        for url in admin_urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 403, f"Coordinator was not blocked on {url}")

    def test_admin_separate_page_and_login_button(self):
        """Separate admin portal page renders admin login button and redirects to admin dashboard."""
        # Unauthenticated GET
        response = self.client.get(reverse('admin_login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Admin Login')
        self.assertContains(response, 'Administrator Portal')

        # Non-admin user cannot log in via admin portal
        response = self.client.post(reverse('admin_login'), {
            'username': 'vol_test',
            'password': 'Password123!'
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        messages = list(response.context['messages'])
        self.assertTrue(any('Invalid username or password' in m.message for m in messages))

        # Admin user login via admin portal button redirects to admin dashboard
        response = self.client.post(reverse('admin_login'), {
            'username': 'admin_test',
            'password': 'Password123!'
        })
        self.assertRedirects(response, reverse('admin_dashboard'))

        # When admin is already logged in, clicking the admin button redirects to admin dashboard
        response = self.client.post(reverse('admin_login'))
        self.assertRedirects(response, reverse('admin_dashboard'))

