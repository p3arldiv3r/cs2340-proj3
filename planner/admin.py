from django.contrib import admin

from .models import CalendarEvent


@admin.register(CalendarEvent)
class CalendarEventAdmin(admin.ModelAdmin):
    list_display = ('title', 'user', 'days', 'start_time', 'starts_on', 'created_at')
    search_fields = ('title', 'user__username')
