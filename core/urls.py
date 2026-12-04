from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('post-login/', views.post_login_redirect, name='post_login_redirect'),

    # Volunteer
    path('volunteer/register/', views.volunteer_register, name='volunteer_register'),
    path('volunteer/verify-otp/', views.otp_verify, name='otp_verify'),
    path('volunteer/dashboard/', views.volunteer_dashboard, name='volunteer_dashboard'),
    path('volunteer/task/<int:task_id>/<str:action>/', views.respond_task, name='respond_task'),

    # Coordinator
    path('coordinator/dashboard/', views.coordinator_dashboard, name='coordinator_dashboard'),
    path('coordinator/log-disaster/', views.log_disaster, name='log_disaster'),
    path('coordinator/incident/<int:disaster_id>/', views.incident_detail, name='incident_detail'),
    path('coordinator/disaster/<int:disaster_id>/resolve/', views.resolve_disaster, name='resolve_disaster'),
    path('coordinator/setup/<int:user_id>/', views.coordinator_setup, name='coordinator_setup'),

    # Super Admin (custom pages; /admin/ is Django's own)
    path('admin-portal/', views.admin_login_page, name='admin_login_page'),
    path('admin-login/', views.admin_login_page, name='admin_login'),
    path('control/dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('control/coordinators/', views.admin_coordinators, name='admin_coordinators'),
    path('control/volunteers/', views.admin_volunteers, name='admin_volunteers'),
    path('control/disasters/', views.admin_disaster_oversight, name='admin_disaster_oversight'),
    path('control/analysis/', views.admin_post_disaster_analysis, name='admin_post_disaster_analysis'),
]
