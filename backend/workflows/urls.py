
from django.urls import path
from . import views

app_name = "workflows"

urlpatterns = [
    # Workflow management
    path("", views.workflow_list, name="list"),
    path("create/", views.workflow_create, name="create"),

    # Approval management
    path("approvals/", views.approval_list, name="approval_list"),
    path(
        "approvals/<int:approval_id>/decision/",
        views.approval_decide,
        name="approval_decide",
    ),

    # Task management
    path("tasks/", views.task_list, name="task_list"),
    path("tasks/create/", views.task_create, name="task_create"),
    path(
        "tasks/<int:task_id>/update/",
        views.task_update,
        name="task_update",
    ),

    # Notification management
    path(
        "notifications/",
        views.notification_list,
        name="notification_list",
    ),
    path(
        "notifications/<int:notification_id>/read/",
        views.notification_mark_read,
        name="notification_read",
    ),

    # Workspace
    path(
        "workspace/<str:section>/",
        views.workspace_section,
        name="section",
    ),

    # Execution management
    path(
        "executions/<int:execution_id>/",
        views.execution_detail,
        name="execution_detail",
    ),

    # Individual workflow operations
    path("<int:pk>/", views.workflow_detail, name="detail"),
    path("<int:pk>/edit/", views.workflow_edit, name="edit"),
    path("<int:pk>/delete/", views.workflow_delete, name="delete"),
    path("<int:pk>/steps/add/", views.workflow_step_create, name="step_create"),
    path("<int:pk>/run/", views.workflow_run, name="run"),
]
