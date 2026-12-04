from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User, Volunteer, Coordinator, Disaster, Skill, Equipment, ResourceLog


class VolunteerRegisterForm(UserCreationForm):
    full_name = forms.CharField(max_length=120)
    phone = forms.CharField(max_length=15)
    address = forms.CharField(max_length=200)
    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    skills = forms.ModelMultipleChoiceField(queryset=Skill.objects.all(), widget=forms.CheckboxSelectMultiple, required=False)
    equipment = forms.ModelMultipleChoiceField(queryset=Equipment.objects.all(), widget=forms.CheckboxSelectMultiple, required=False)

    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']


class OTPForm(forms.Form):
    otp_code = forms.CharField(max_length=6, label="Enter the 6-digit code")


class CoordinatorAddForm(forms.ModelForm):
    full_name = forms.CharField(max_length=120)
    email = forms.EmailField()

    class Meta:
        model = Coordinator
        fields = ['designation', 'area_assigned']


class CoordinatorSetupForm(forms.Form):
    phone = forms.CharField(max_length=15, label="Phone number")
    password1 = forms.CharField(widget=forms.PasswordInput, label="Create password")
    password2 = forms.CharField(widget=forms.PasswordInput, label="Confirm password")


class DisasterLogForm(forms.ModelForm):
    latitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    longitude = forms.FloatField(widget=forms.HiddenInput(), required=False)
    required_skills = forms.ModelMultipleChoiceField(
        queryset=Skill.objects.all(), widget=forms.CheckboxSelectMultiple, required=False)
    required_volunteers = forms.IntegerField(min_value=1, initial=1)
    max_distance_km = forms.FloatField(min_value=1, initial=10.0)

    class Meta:
        model = Disaster
        fields = ['disaster_type', 'severity', 'description', 'latitude', 'longitude',
                  'required_volunteers', 'required_skills', 'max_distance_km']


class ResourceLogForm(forms.ModelForm):
    class Meta:
        model = ResourceLog
        fields = ['item_name', 'quantity']
