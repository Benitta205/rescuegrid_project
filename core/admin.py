from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User, Volunteer, Coordinator, Disaster, Task, Skill, Equipment, OTP, ResourceLog


class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (('Role', {'fields': ('role',)}),)
    list_display = ['username', 'email', 'role', 'is_active']


admin.site.register(User, CustomUserAdmin)
admin.site.register(Volunteer)
admin.site.register(Coordinator)
admin.site.register(Disaster)
admin.site.register(Task)
admin.site.register(Skill)
admin.site.register(Equipment)
admin.site.register(OTP)
admin.site.register(ResourceLog)
