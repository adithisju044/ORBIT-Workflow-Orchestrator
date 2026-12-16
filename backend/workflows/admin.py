
from django.contrib import admin
from .models import (
    Workflow,
    WorkflowStep,
    WorkflowExecution,
    StepExecution,
    Approval,
    Task,
    AuditLog,
    Notification,
)


class WorkflowStepInline(admin.TabularInline):
    model = WorkflowStep
    extra = 0


@admin.register(Workflow)
class WorkflowAdmin(admin.ModelAdmin):
    list_display = (
        "name", "trigger_type", "status",
        "created_by", "created_at",
    )
    list_filter = ("status", "trigger_type")
    search_fields = ("name", "description")
    inlines = [WorkflowStepInline]


@admin.register(WorkflowExecution)
class WorkflowExecutionAdmin(admin.ModelAdmin):
    list_display = (
        "id", "workflow", "initiated_by",
        "status", "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("workflow__name",)


@admin.register(StepExecution)
class StepExecutionAdmin(admin.ModelAdmin):
    list_display = (
        "step_name", "execution",
        "action_type", "status",
    )
    list_filter = ("status", "action_type")
    search_fields = ("step_name",)


@admin.register(Approval)
class ApprovalAdmin(admin.ModelAdmin):
    list_display = (
        "id", "execution", "assigned_to",
        "status", "created_at", "decided_at",
    )
    list_filter = ("status", "created_at")
    search_fields = (
        "execution__workflow__name",
        "assigned_to__username",
    )


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = (
        "title", "assigned_to", "created_by",
        "priority", "status", "due_date",
    )
    list_filter = ("status", "priority")
    search_fields = ("title", "assigned_to__username")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = (
        "user", "action", "entity_type",
        "entity_id", "created_at",
    )
    list_filter = ("action", "entity_type", "created_at")
    search_fields = ("description", "user__username")
    readonly_fields = (
        "user", "action", "description",
        "entity_type", "entity_id",
        "metadata", "created_at",
    )


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "recipient",
        "notification_type",
        "is_read",
        "created_at",
    )
    list_filter = (
        "notification_type",
        "is_read",
        "created_at",
    )
    search_fields = (
        "title",
        "message",
        "recipient__username",
    )
    readonly_fields = ("created_at",)
