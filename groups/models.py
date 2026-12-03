from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class InterestGroup(models.Model):
    name = models.CharField(max_length=100)
    interest = models.CharField(max_length=100)
    description = models.TextField(max_length=1500)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='created_interest_groups')
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, through='Membership', related_name='interest_groups')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'pk']
        constraints = [models.UniqueConstraint(Lower('name'), name='unique_interest_group_name')]

    def __str__(self):
        return self.name


class Membership(models.Model):
    group = models.ForeignKey(InterestGroup, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['group', 'user'], name='unique_group_membership')]
