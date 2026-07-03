# autograder/urls.py
from django.urls import path
from django.contrib.auth import views as auth_views

from . import views

urlpatterns = [
    # Student API
    path('grade/', views.grade_answer, name='grade_answer'),
    path('download-report/<int:answer_id>/', views.download_report_card, name='download_report_card'),
    path('download-multi-report/', views.download_multi_report, name='download_multi_report'),
    
    # Student Interface
    path('', views.student_interface, name='student_interface'),
    path('multi/', views.student_interface_multi, name='student_interface_multi'),
    
    # Teacher Interfaces
    path('teacher/dashboard/', views.teacher_dashboard, name='teacher_dashboard'),
    path('teacher/add-question/', views.add_teacher_question, name='add_teacher_question'),
    path('teacher/delete/<str:question_id>/', views.delete_teacher_question, name='delete_teacher_question'),
    path('teacher/question/<str:question_id>/analytics/', views.question_analytics, name='question_analytics'),

     # Authentication
    path('login/', views.RoleBasedLoginView.as_view(), name='login'),
    path('student/login/', views.StudentLoginView.as_view(), name='student_login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('signup/', views.student_signup, name='student_signup'),   # NAYA
]