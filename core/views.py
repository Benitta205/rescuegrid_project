import random
from functools import wraps
from django.contrib.auth import login as auth_login, logout as auth_logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.contrib import messages
from django.core.mail import send_mail
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.conf import settings
from django.urls import reverse

from .forms import (VolunteerRegisterForm, OTPForm, CoordinatorAddForm,
                     CoordinatorSetupForm, DisasterLogForm, ResourceLogForm)
from .models import User, Volunteer, Coordinator, Disaster, Task, Skill, OTP, ResourceLog, haversine_km
from .notifications import send_task_sms_notification
from .analytics import get_post_disaster_analysis


def role_required(*allowed_roles):
    """
    Decorator for views that enforces authentication and user role checks.
    If the user is not authenticated, redirects to LOGIN_URL with next parameter.
    If the user's role is not in allowed_roles (and not superuser for 'admin'),
    raises PermissionDenied (HTTP 403).
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
            user_role = getattr(request.user, 'role', None)
            is_allowed = (user_role in allowed_roles) or (request.user.is_superuser and 'admin' in allowed_roles)
            if not is_allowed:
                raise PermissionDenied("You do not have permission to access this page.")
            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


def home(request):
    return render(request, 'core/home.html')


def login_view(request):
    if request.user.is_authenticated:
        return redirect('post_login_redirect')

    if request.method == 'POST':
        login_input = request.POST.get('username', '').strip()
        password = request.POST.get('password')

        # 1. Try direct authentication with the entered text as username
        user = authenticate(request, username=login_input, password=password)

        # 2. If not authenticated, check if the input matches an email address
        if not user:
            user_by_email = User.objects.filter(email__iexact=login_input).first()
            if user_by_email:
                user = authenticate(request, username=user_by_email.username, password=password)

        if user is not None and user.is_active:
            auth_login(request, user)
            # Read role from user account on the server and redirect to matching dashboard
            role = getattr(user, 'role', None)
            if role == 'volunteer':
                return redirect('volunteer_dashboard')
            elif role == 'coordinator':
                return redirect('coordinator_dashboard')
            elif role == 'admin' or user.is_superuser:
                return redirect('admin_dashboard')
            return redirect('post_login_redirect')

        # Show only a generic "Invalid username or password" error
        messages.error(request, 'Invalid username or password.')

    return render(request, 'core/login.html')


@login_required
def post_login_redirect(request):
    role = getattr(request.user, 'role', None)
    if role == 'volunteer':
        return redirect('volunteer_dashboard')
    if role == 'coordinator':
        return redirect('coordinator_dashboard')
    if role == 'admin' or request.user.is_superuser:
        return redirect('admin_dashboard')
    return redirect('home')


def admin_login_page(request):
    """
    Dedicated page to place admin login button that redirects to admin dashboard.
    """
    if request.method == 'POST':
        # If already authenticated as admin, button click submits and redirects
        if request.user.is_authenticated and (getattr(request.user, 'role', None) == 'admin' or request.user.is_superuser):
            return redirect('admin_dashboard')

        login_input = request.POST.get('username', '').strip()
        password = request.POST.get('password')

        user = authenticate(request, username=login_input, password=password)
        if not user:
            user_by_email = User.objects.filter(email__iexact=login_input).first()
            if user_by_email:
                user = authenticate(request, username=user_by_email.username, password=password)

        if user is not None and user.is_active and (user.role == 'admin' or user.is_superuser):
            auth_login(request, user)
            return redirect('admin_dashboard')

        messages.error(request, 'Invalid username or password.')

    is_admin_user = request.user.is_authenticated and (getattr(request.user, 'role', None) == 'admin' or request.user.is_superuser)
    return render(request, 'core/admin_login.html', {'is_admin_user': is_admin_user})


def logout_view(request):
    auth_logout(request)
    return redirect('home')


# ---------- Volunteer ----------

def volunteer_register(request):
    if request.method == 'POST':
        form = VolunteerRegisterForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.role = 'volunteer'
            user.is_active = False  # activated after OTP verification
            user.save()
            Volunteer.objects.create(
                user=user,
                full_name=form.cleaned_data['full_name'],
                phone=form.cleaned_data['phone'],
                address=form.cleaned_data['address'],
                latitude=form.cleaned_data.get('latitude'),
                longitude=form.cleaned_data.get('longitude'),
            ).skills.set(form.cleaned_data['skills'])
            volunteer = Volunteer.objects.get(user=user)
            volunteer.equipment.set(form.cleaned_data['equipment'])

            code = f"{random.randint(100000, 999999)}"
            OTP.objects.create(user=user, otp_code=code)
            send_mail('Your RescueGrid OTP', f'Your verification code is {code}',
                       settings.DEFAULT_FROM_EMAIL, [user.email])
            request.session['pending_user_id'] = user.id
            messages.info(request, 'OTP sent to your email (check the terminal console in dev mode).')
            return redirect('otp_verify')
    else:
        form = VolunteerRegisterForm()
    return render(request, 'core/volunteer_register.html', {'form': form})


def otp_verify(request):
    user_id = request.session.get('pending_user_id')
    user = get_object_or_404(User, id=user_id) if user_id else None
    if request.method == 'POST' and user:
        form = OTPForm(request.POST)
        if form.is_valid():
            otp = OTP.objects.filter(user=user, is_used=False).order_by('-created_at').first()
            if otp and otp.otp_code == form.cleaned_data['otp_code'] and otp.is_valid():
                otp.is_used = True
                otp.save()
                user.is_active = True
                user.save()
                volunteer = Volunteer.objects.get(user=user)
                volunteer.is_verified = True
                volunteer.save()
                messages.success(request, 'Verified! You can now log in.')
                return redirect('login')
            messages.error(request, 'Invalid or expired OTP.')
    else:
        form = OTPForm()
    return render(request, 'core/otp_verify.html', {'form': form, 'user': user})


@role_required('volunteer')
def volunteer_dashboard(request):
    volunteer = get_object_or_404(Volunteer, user=request.user)
    if request.method == 'POST' and 'toggle_status' in request.POST:
        volunteer.status = 'unavailable' if volunteer.status == 'available' else 'available'
        volunteer.save()
        return redirect('volunteer_dashboard')

    pending_task = volunteer.tasks.filter(response='pending').order_by('-assigned_at').first()
    if pending_task and pending_task.is_expired():
        pending_task.response = 'expired'
        pending_task.save()
        auto_fill_disaster(pending_task.disaster)
        pending_task = None

    history = volunteer.tasks.exclude(response='pending').order_by('-assigned_at')
    return render(request, 'core/volunteer_dashboard.html', {
        'volunteer': volunteer, 'pending_task': pending_task, 'history': history,
    })


@role_required('volunteer')
def respond_task(request, task_id, action):
    task = get_object_or_404(Task, id=task_id, volunteer__user=request.user)
    if task.response == 'pending' and not task.is_expired():
        task.response = 'accepted' if action == 'accept' else 'rejected'
        task.responded_at = timezone.now()
        task.save()

        disaster = task.disaster
        if task.response == 'accepted' and disaster.is_fully_staffed():
            # Required count reached — cancel any other still-pending tasks for this disaster.
            disaster.tasks.filter(response='pending').update(response='expired', responded_at=timezone.now())
        elif task.response == 'rejected':
            # A slot opened up — try to fill it automatically.
            auto_fill_disaster(disaster)
    return redirect('volunteer_dashboard')


# ---------- Coordinator ----------

@role_required('coordinator')
def coordinator_dashboard(request):
    coordinator = get_object_or_404(Coordinator, user=request.user)
    disasters = Disaster.objects.filter(coordinator=coordinator).order_by('-created_at')
    return render(request, 'core/coordinator_dashboard.html', {
        'coordinator': coordinator,
        'disasters': disasters,
        'active_count': disasters.filter(status='active').count(),
        'resolved_count': disasters.filter(status='resolved').count(),
        'pending_tasks': Task.objects.filter(disaster__coordinator=coordinator, response='pending').count(),
        'available_volunteers': Volunteer.objects.filter(status='available').count(),
    })


def auto_fill_disaster(disaster):
    """
    Assigns volunteers to a disaster automatically until required_volunteers
    is reached (counting only 'accepted' tasks), using a tiered fallback:
      1. Matching skill AND within max_distance_km
      2. Matching skill, distance relaxed
      3. Any skill, within max_distance_km
      4. Any skill, distance relaxed (last resort, nearest first)
    Volunteers already tasked (pending or accepted) for this disaster are skipped.
    """
    if disaster.status == 'resolved':
        return []

    needed = disaster.required_volunteers - disaster.accepted_count()
    if needed <= 0:
        return []

    already_tasked_ids = disaster.tasks.values_list('volunteer_id', flat=True)

    candidates = Volunteer.objects.filter(
        status='available', is_verified=True
    ).exclude(id__in=already_tasked_ids)

    required_skill_ids = list(disaster.required_skills.values_list('id', flat=True))

    def with_distance(qs):
        out = []
        for v in qs:
            d = haversine_km(disaster.latitude, disaster.longitude, v.latitude, v.longitude)
            out.append((v, d))
        return out

    def skill_match(v):
        if not required_skill_ids:
            return True
        return v.skills.filter(id__in=required_skill_ids).exists()

    scored = with_distance(candidates)

    tier1 = sorted([(v, d) for v, d in scored if skill_match(v) and d is not None and d <= disaster.max_distance_km], key=lambda x: x[1])
    tier2 = sorted([(v, d) for v, d in scored if skill_match(v) and (d is None or d > disaster.max_distance_km)], key=lambda x: (x[1] is None, x[1]))
    tier3 = sorted([(v, d) for v, d in scored if not skill_match(v) and d is not None and d <= disaster.max_distance_km], key=lambda x: x[1])
    tier4 = sorted([(v, d) for v, d in scored if not skill_match(v) and (d is None or d > disaster.max_distance_km)], key=lambda x: (x[1] is None, x[1]))

    ranked = tier1 + tier2 + tier3 + tier4
    newly_assigned = []
    for v, d in ranked:
        if needed <= 0:
            break
        task = Task.objects.create(
            disaster=disaster,
            volunteer=v,
            assigned_by=disaster.coordinator,
            notified_via='SMS'
        )
        send_task_sms_notification(task)
        newly_assigned.append(v)
        needed -= 1
    return newly_assigned


@role_required('coordinator')
def log_disaster(request):
    coordinator = get_object_or_404(Coordinator, user=request.user)
    if request.method == 'POST':
        form = DisasterLogForm(request.POST)
        if form.is_valid():
            disaster = form.save(commit=False)
            disaster.coordinator = coordinator
            disaster.save()
            form.save_m2m()
            assigned = auto_fill_disaster(disaster)
            if assigned:
                messages.success(request, f"Disaster logged — {len(assigned)} volunteer(s) auto-assigned and notified via SMS.")
            else:
                messages.info(request, "Disaster logged — no matching available volunteers found yet.")
            return redirect('incident_detail', disaster_id=disaster.id)
    else:
        form = DisasterLogForm()
    return render(request, 'core/log_disaster.html', {'form': form})


@role_required('coordinator')
def resolve_disaster(request, disaster_id):
    """
    Marks an active disaster as resolved.
    Security: Only the coordinator who logged this disaster can mark it as resolved.
    """
    if request.method != 'POST':
        messages.error(request, 'Invalid request method.')
        return redirect('coordinator_dashboard')

    disaster = get_object_or_404(Disaster, id=disaster_id)

    try:
        current_coordinator = request.user.coordinator
    except (AttributeError, Coordinator.DoesNotExist):
        messages.error(request, 'Only coordinators can resolve disasters.')
        return redirect('home')

    if disaster.coordinator != current_coordinator:
        messages.error(request, 'Permission denied: Only the coordinator who logged this disaster can mark it as resolved.')
        return redirect('coordinator_dashboard')

    if disaster.status == 'resolved':
        messages.info(request, f"Disaster '{disaster.get_disaster_type_display()}' is already marked as resolved.")
    else:
        disaster.status = 'resolved'
        disaster.resolved_at = timezone.now()
        disaster.save()
        disaster.tasks.filter(response='pending').update(
            response='expired',
            responded_at=timezone.now()
        )
        messages.success(request, f"Disaster '{disaster.get_disaster_type_display()}' has been successfully marked as resolved.")

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('incident_detail', disaster_id=disaster.id)


@role_required('coordinator', 'admin')
def incident_detail(request, disaster_id):
    disaster = get_object_or_404(Disaster, id=disaster_id)

    is_coordinator_owner = (
        request.user.is_authenticated and
        hasattr(request.user, 'coordinator') and
        disaster.coordinator == request.user.coordinator
    )

    if request.method == 'POST' and 'assign_volunteer' in request.POST:
        if disaster.status == 'resolved':
            messages.error(request, 'Cannot assign volunteers to a resolved disaster.')
            return redirect('incident_detail', disaster_id=disaster.id)
        volunteer = get_object_or_404(Volunteer, id=request.POST['assign_volunteer'])
        task = Task.objects.create(
            disaster=disaster,
            volunteer=volunteer,
            assigned_by=disaster.coordinator,
            notified_via='SMS'
        )
        send_task_sms_notification(task)
        messages.success(request, f'Manually assigned to {volunteer.full_name} — SMS notification dispatched to {volunteer.phone}.')
        return redirect('incident_detail', disaster_id=disaster.id)

    if request.method == 'POST' and 'log_resource' in request.POST:
        rform = ResourceLogForm(request.POST)
        if rform.is_valid():
            res = rform.save(commit=False)
            res.disaster = disaster
            res.coordinator = disaster.coordinator
            res.save()
            return redirect('incident_detail', disaster_id=disaster.id)

    if disaster.status == 'active':
        expired_any = False
        for t in disaster.tasks.filter(response='pending'):
            if t.is_expired():
                t.response = 'expired'
                t.save()
                expired_any = True
        if expired_any:
            auto_fill_disaster(disaster)

    tasks = disaster.tasks.all().order_by('-assigned_at')

    skill_filter = request.GET.get('skill')
    volunteers = Volunteer.objects.filter(status='available', is_verified=True).exclude(
        id__in=disaster.tasks.values_list('volunteer_id', flat=True)
    )
    if skill_filter:
        volunteers = volunteers.filter(skills__name=skill_filter)

    return render(request, 'core/incident_detail.html', {
        'disaster': disaster,
        'volunteers': volunteers,
        'tasks': tasks,
        'skills': Skill.objects.all(),
        'resource_form': ResourceLogForm(),
        'accepted_count': disaster.accepted_count(),
        'is_fully_staffed': disaster.is_fully_staffed(),
        'is_coordinator_owner': is_coordinator_owner,
    })


# ---------- Super Admin (custom pages; Django /admin/ also available) ----------

def is_admin(user):
    return user.is_authenticated and user.role == 'admin'


@role_required('admin')
def admin_dashboard(request):
    analysis = get_post_disaster_analysis()
    return render(request, 'core/admin_dashboard.html', {
        'coordinator_count': Coordinator.objects.count(),
        'volunteer_count': Volunteer.objects.count(),
        'active_disasters': Disaster.objects.filter(status='active').count(),
        'resolved_disasters': Disaster.objects.filter(status='resolved').count(),
        'analysis': analysis,
    })


@role_required('admin')
def admin_post_disaster_analysis(request):
    status_filter = request.GET.get('status')
    type_filter = request.GET.get('type')
    area_filter = request.GET.get('area')
    analysis = get_post_disaster_analysis(
        status_filter=status_filter,
        type_filter=type_filter,
        area_filter=area_filter,
    )
    return render(request, 'core/admin_post_disaster_analysis.html', {
        'analysis': analysis,
    })


@role_required('admin')
def admin_coordinators(request):
    if request.method == 'POST':
        if 'add_coordinator' in request.POST:
            form = CoordinatorAddForm(request.POST)
            if form.is_valid():
                username = form.cleaned_data['email'].split('@')[0]
                user = User.objects.create_user(
                    username=username, 
                    email=form.cleaned_data['email'],
                    role='coordinator', 
                    is_active=False, 
                    password=None
                )
                user.set_unusable_password()
                user.save()

                Coordinator.objects.create(
                    user=user, 
                    full_name=form.cleaned_data['full_name'],
                    designation=form.cleaned_data['designation'],
                    area_assigned=form.cleaned_data['area_assigned'],
                    added_by=request.user,
                )

                # --- BUILD THE DYNAMIC LINK ---
                # 'coordinator_setup' must match the name in your urls.py
                setup_path = reverse('coordinator_setup', kwargs={'user_id': user.id})
                setup_url = request.build_absolute_uri(setup_path)

                email_body = (
                    f"Hello {form.cleaned_data['full_name']},\n\n"
                    f"You have been added as a Coordinator for RescueGrid.\n"
                    f"Please click the link below to set up your password and phone number:\n\n"
                    f"{setup_url}\n\n"
                    f"Thank you!"
                )

                send_mail(
                    'Complete your RescueGrid Coordinator account',
                    email_body,
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email]
                )

                messages.success(request, f"Coordinator added — setup email sent to {user.email}")
                return redirect('admin_coordinators')

        elif 'toggle_id' in request.POST:
            coord = get_object_or_404(Coordinator, id=request.POST['toggle_id'])
            coord.account_status = 'deactivated' if coord.account_status == 'active' else 'active'
            coord.user.is_active = (coord.account_status == 'active')
            coord.user.save()
            coord.save()
            return redirect('admin_coordinators')

    return render(request, 'core/admin_coordinators.html', {
        'form': CoordinatorAddForm(), 
        'coordinators': Coordinator.objects.all(),
    })


@role_required('admin')
def admin_volunteers(request):
    if request.method == 'POST' and 'toggle_id' in request.POST:
        vol = get_object_or_404(Volunteer, id=request.POST['toggle_id'])
        vol.user.is_active = not vol.user.is_active
        vol.user.save()
        return redirect('admin_volunteers')
    return render(request, 'core/admin_volunteers.html', {'volunteers': Volunteer.objects.all()})


@role_required('admin')
def admin_disaster_oversight(request):
    tab = request.GET.get('tab', 'active')
    if tab == 'history':
        disasters = Disaster.objects.filter(status='resolved')
    else:
        disasters = Disaster.objects.filter(status='active')
    return render(request, 'core/admin_disaster_oversight.html', {'disasters': disasters, 'tab': tab})


def coordinator_setup(request, user_id):
    user = get_object_or_404(User, id=user_id, role='coordinator')
    coordinator = get_object_or_404(Coordinator, user=user)
    if request.method == 'POST':
        form = CoordinatorSetupForm(request.POST)
        if form.is_valid():
            if form.cleaned_data['password1'] != form.cleaned_data['password2']:
                messages.error(request, 'Passwords do not match.')
            else:
                user.set_password(form.cleaned_data['password1'])
                user.is_active = True
                user.save()
                coordinator.phone = form.cleaned_data['phone']
                coordinator.account_status = 'active'
                coordinator.save()
                messages.success(request, 'Account activated — please log in.')
                return redirect('login')
    else:
        form = CoordinatorSetupForm()
    return render(request, 'core/coordinator_setup.html', {'form': form, 'coordinator': coordinator})
