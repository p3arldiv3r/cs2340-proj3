from django import forms

from .models import DEFAULT_REMINDERS, REMINDER_CHOICES


class ConfirmEventsForm(forms.Form):
    """Step 3 of Story 13: nothing is created without this explicit consent."""
    reminders = forms.TypedMultipleChoiceField(
        choices=REMINDER_CHOICES, coerce=int, required=False, initial=DEFAULT_REMINDERS,
        widget=forms.CheckboxSelectMultiple, label='Remind me')
    consent = forms.BooleanField(error_messages={
        'required': 'Please check the box to confirm before I add these events.'})
