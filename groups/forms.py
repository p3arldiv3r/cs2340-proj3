from django import forms
from .models import InterestGroup


class GroupForm(forms.ModelForm):
    class Meta:
        model = InterestGroup
        fields = ['name', 'interest', 'description']
        labels = {'interest': 'Shared interest', 'description': 'About this group'}
        widgets = {'description': forms.Textarea(attrs={'rows': 4})}
        help_texts = {'description': 'Describe what members can enjoy together. Do not include private contact details.'}

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if InterestGroup.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError('A group with this name already exists. Choose another name or join that group.')
        return name
