from django.urls import path

from . import views

app_name = 'planner'

urlpatterns = [
    path('', views.my_calendar, name='calendar'),
    path('add/', views.choose, name='choose'),
    path('add/review/', views.review, name='review'),
    path('events/<int:pk>/remove/', views.remove, name='remove'),
    path('export.ics', views.export, name='export'),
    path('feed/<str:token>.ics', views.feed, name='feed'),
    path('feed/reset/', views.reset_feed, name='reset_feed'),
]
