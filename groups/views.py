from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from .forms import GroupForm
from .models import InterestGroup, Membership


def index(request):
    return render(request, 'groups/index.html', {'groups': InterestGroup.objects.all(),
        'my_groups': request.user.interest_groups.all() if request.user.is_authenticated else []})


@login_required
@require_http_methods(['GET', 'POST'])
def create(request):
    form = GroupForm(request.POST if request.method == 'POST' else None,
                     initial={'name': request.GET.get('name', '')[:100],
                              'interest': request.GET.get('interest', '')[:100]})
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                group = form.save(commit=False)
                group.creator = request.user
                group.save()
                Membership.objects.create(group=group, user=request.user)
        except IntegrityError:
            form.add_error('name', 'This group name is already taken. Please choose another.')
        else:
            messages.success(request, 'Your group was created. You are its first member.')
            return redirect('groups:detail', pk=group.pk)
    return render(request, 'groups/create.html', {'form': form})


@require_http_methods(['GET', 'POST'])
def detail(request, pk):
    group = get_object_or_404(InterestGroup, pk=pk)
    if request.method == 'POST':
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.path)
        _, created = Membership.objects.get_or_create(group=group, user=request.user)
        messages.success(request, 'You joined this group.' if created else 'You are already a member of this group.')
        return redirect('groups:detail', pk=group.pk)
    member = request.user.is_authenticated and group.members.filter(pk=request.user.pk).exists()
    return render(request, 'groups/detail.html', {'group': group, 'is_member': member})
