from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from datetime import timedelta
from math import radians, sin, cos, sqrt, atan2


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two lat/long points, in kilometers."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    R = 6371.0
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return R * 2 * atan2(sqrt(a), sqrt(1 - a))


class User(AbstractUser):
    """Custom user model. `role` drives which dashboard a person lands on after login."""
    ROLE_CHOICES = [
        ('admin', 'Super Admin'),
        ('coordinator', 'Coordinator'),
        ('volunteer', 'Volunteer'),
    ]
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='volunteer')

    def __str__(self):
        return f"{self.username} ({self.role})"


class Skill(models.Model):
    name = models.CharField(max_length=60, unique=True)

    def __str__(self):
        return self.name


class Equipment(models.Model):
    name = models.CharField(max_length=60, unique=True)

    def __str__(self):
        return self.name


class Volunteer(models.Model):
    STATUS_CHOICES = [('available', 'Available'), ('unavailable', 'Unavailable')]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='volunteer')
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15)
    address = models.CharField(max_length=200)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    skills = models.ManyToManyField(Skill, blank=True, related_name='volunteers')
    equipment = models.ManyToManyField(Equipment, blank=True, related_name='volunteers')
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='unavailable')
    is_verified = models.BooleanField(default=False)

    def __str__(self):
        return self.full_name


class Coordinator(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending Setup'),
        ('active', 'Active'),
        ('deactivated', 'Deactivated'),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='coordinator')
    full_name = models.CharField(max_length=120)
    designation = models.CharField(max_length=100)
    area_assigned = models.CharField(max_length=100)
    phone = models.CharField(max_length=15, blank=True)
    added_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='coordinators_added')
    account_status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='pending')

    def __str__(self):
        return self.full_name


class Disaster(models.Model):
    TYPE_CHOICES = [('flood', 'Flood'), ('landslide', 'Landslide'), ('storm', 'Storm'), ('other', 'Other')]
    SEVERITY_CHOICES = [('low', 'Low'), ('medium', 'Medium'), ('high', 'High')]
    STATUS_CHOICES = [('active', 'Active'), ('resolved', 'Resolved')]

    coordinator = models.ForeignKey(Coordinator, on_delete=models.CASCADE, related_name='disasters')
    disaster_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    description = models.TextField()
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default='medium')
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    # Automatic matching parameters (set by coordinator when logging the disaster)
    required_volunteers = models.PositiveIntegerField(default=1)
    required_skills = models.ManyToManyField(Skill, blank=True, related_name='disasters')
    max_distance_km = models.FloatField(default=10.0)

    def accepted_count(self):
        return self.tasks.filter(response='accepted').count()

    def is_fully_staffed(self):
        return self.accepted_count() >= self.required_volunteers

    def __str__(self):
        return f"{self.get_disaster_type_display()} — {self.description[:30]}"


class Task(models.Model):
    RESPONSE_CHOICES = [
        ('pending', 'Pending'), ('accepted', 'Accepted'),
        ('rejected', 'Rejected'), ('expired', 'Expired'),
    ]
    disaster = models.ForeignKey(Disaster, on_delete=models.CASCADE, related_name='tasks')
    volunteer = models.ForeignKey(Volunteer, on_delete=models.CASCADE, related_name='tasks')
    assigned_by = models.ForeignKey(Coordinator, on_delete=models.SET_NULL, null=True, related_name='tasks_assigned')
    assigned_at = models.DateTimeField(auto_now_add=True)
    response_deadline = models.DateTimeField(blank=True)
    response = models.CharField(max_length=10, choices=RESPONSE_CHOICES, default='pending')
    responded_at = models.DateTimeField(null=True, blank=True)
    notified_via = models.CharField(max_length=60, default='SMS')

    def save(self, *args, **kwargs):
        if not self.response_deadline:
            self.response_deadline = timezone.now() + timedelta(minutes=10)
        super().save(*args, **kwargs)

    def is_expired(self):
        return self.response == 'pending' and timezone.now() > self.response_deadline

    def __str__(self):
        return f"{self.volunteer} -> {self.disaster} ({self.response})"


class ResourceLog(models.Model):
    disaster = models.ForeignKey(Disaster, on_delete=models.CASCADE, related_name='resources')
    coordinator = models.ForeignKey(Coordinator, on_delete=models.SET_NULL, null=True)
    item_name = models.CharField(max_length=100)
    quantity = models.PositiveIntegerField()
    logged_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.item_name} x{self.quantity} — {self.disaster}"


class OTP(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='otps')
    otp_code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    is_used = models.BooleanField(default=False)

    def is_valid(self):
        return not self.is_used and timezone.now() < self.created_at + timedelta(minutes=10)

    def __str__(self):
        return f"OTP for {self.user} ({'used' if self.is_used else 'active'})"
