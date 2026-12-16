
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.views.decorators.http import require_POST
from django.http import HttpResponseForbidden, Http404
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.urls import reverse

from .models import (
    Workflow,
    WorkflowExecution,
    StepExecution,
    Approval,
    Task,
    AuditLog,
    Notification,
)

from .forms import WorkflowForm, WorkflowStepForm
from .services import start_workflow, execute_workflow, resolve_approval


# =========================================================
# AUDIT LOG HELPER
# =========================================================

def record_audit(
    user,
    action,
    description,
    entity_type="",
    entity_id=None,
    metadata=None,
):
    AuditLog.objects.create(
        user=user,
        action=action,
        description=description,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata=metadata or {},
    )


# =========================================================
# NOTIFICATION HELPER
# =========================================================

def create_notification(
    recipient,
    title,
    message,
    notification_type,
    related_url="",
):
    if recipient and recipient.is_active:
        Notification.objects.create(
            recipient=recipient,
            title=title,
            message=message,
            notification_type=notification_type,
            related_url=related_url,
        )


# =========================================================
# WORKFLOW MANAGEMENT
# =========================================================

@login_required
def workflow_list(request):
    workflows = Workflow.objects.select_related("created_by").all()

    return render(request, "workflows/workflow_list.html", {
        "workflows": workflows,
        "total_workflows": workflows.count(),
        "active_workflows": workflows.filter(status="active").count(),
    })


@login_required
def workflow_create(request):
    if request.method == "POST":
        form = WorkflowForm(request.POST)

        if form.is_valid():
            workflow = form.save(commit=False)
            workflow.created_by = request.user
            workflow.save()

            record_audit(
                request.user,
                "workflow_created",
                f"Created workflow: {workflow.name}",
                "Workflow",
                workflow.pk,
            )

            messages.success(request, "Workflow created successfully.")
            return redirect("workflows:list")
    else:
        form = WorkflowForm()

    return render(request, "workflows/workflow_form.html", {
        "form": form,
        "page_title": "Create workflow",
    })


@login_required
def workflow_edit(request, pk):
    workflow = get_object_or_404(Workflow, pk=pk)

    if request.method == "POST":
        form = WorkflowForm(request.POST, instance=workflow)

        if form.is_valid():
            form.save()
            messages.success(request, "Workflow updated successfully.")
            return redirect("workflows:detail", pk=workflow.pk)
    else:
        form = WorkflowForm(instance=workflow)

    return render(request, "workflows/workflow_form.html", {
        "form": form,
        "page_title": "Edit workflow",
    })


@login_required
@require_POST
def workflow_delete(request, pk):
    workflow = get_object_or_404(Workflow, pk=pk)

    workflow_name = workflow.name
    workflow_id = workflow.pk

    record_audit(
        request.user,
        "workflow_created",
        f"Workflow deleted: {workflow_name}",
        "Workflow",
        workflow_id,
        {"operation": "delete"},
    )

    workflow.delete()

    messages.success(request, "Workflow deleted successfully.")
    return redirect("workflows:list")


@login_required
def workflow_detail(request, pk):
    workflow = get_object_or_404(
        Workflow.objects.prefetch_related("steps", "executions"),
        pk=pk,
    )

    return render(request, "workflows/workflow_detail.html", {
        "workflow": workflow,
        "steps": workflow.steps.all(),
        "executions": workflow.executions.all()[:5],
    })


@login_required
def workflow_step_create(request, pk):
    workflow = get_object_or_404(Workflow, pk=pk)

    if request.method == "POST":
        form = WorkflowStepForm(request.POST)

        if form.is_valid():
            step = form.save(commit=False)
            step.workflow = workflow
            step.save()

            messages.success(request, "Workflow step added successfully.")
            return redirect("workflows:detail", pk=workflow.pk)
    else:
        form = WorkflowStepForm()

    return render(request, "workflows/workflow_step_form.html", {
        "form": form,
        "workflow": workflow,
    })


@login_required
@require_POST
def workflow_run(request, pk):
    workflow = get_object_or_404(Workflow, pk=pk)

    input_data = request.POST.dict()
    input_data.pop("csrfmiddlewaretoken", None)

    if input_data.get("estimated_cost"):
        try:
            input_data["estimated_cost"] = float(
                input_data["estimated_cost"]
            )
        except ValueError:
            messages.error(request, "Estimated cost must be a number.")
            return redirect("workflows:detail", pk=workflow.pk)

    try:
        execution = start_workflow(
            workflow_id=workflow.pk,
            user=request.user,
            input_data=input_data,
        )

        execution = execute_workflow(execution.pk)

        record_audit(
            request.user,
            "workflow_executed",
            f"Executed workflow: {workflow.name}. Status: {execution.get_status_display()}",
            "WorkflowExecution",
            execution.pk,
        )

        if execution.status == "waiting_approval":
            messages.info(
                request,
                "Workflow paused. A manager decision is required.",
            )
        elif execution.status == "success":
            messages.success(
                request,
                "Workflow execution completed successfully.",
            )
        else:
            messages.warning(
                request,
                f"Workflow status: {execution.get_status_display()}.",
            )

        return redirect(
            "workflows:execution_detail",
            execution_id=execution.pk,
        )

    except ValueError as error:
        messages.error(request, str(error))
        return redirect("workflows:detail", pk=workflow.pk)


# =========================================================
# EXECUTION MANAGEMENT
# =========================================================

@login_required
def execution_detail(request, execution_id):
    execution = get_object_or_404(
        WorkflowExecution.objects.select_related(
            "workflow",
            "initiated_by",
        ).prefetch_related("step_executions"),
        pk=execution_id,
    )

    return render(request, "workflows/execution_detail.html", {
        "execution": execution,
        "step_executions": execution.step_executions.all(),
    })


# =========================================================
# APPROVAL MANAGEMENT
# =========================================================

@login_required
def approval_list(request):
    if not request.user.is_staff and not request.user.is_superuser:
        return HttpResponseForbidden(
            "Only authorized staff members can access approvals."
        )

    approvals = Approval.objects.select_related(
        "execution",
        "execution__workflow",
        "execution__initiated_by",
        "step_execution",
        "assigned_to",
    ).filter(status="pending")

    if not request.user.is_superuser:
        approvals = approvals.filter(
            Q(assigned_to=request.user) |
            Q(assigned_to__isnull=True)
        )

    recent_approvals = Approval.objects.select_related(
        "execution",
        "execution__workflow",
        "assigned_to",
    ).exclude(status="pending")

    if not request.user.is_superuser:
        recent_approvals = recent_approvals.filter(
            Q(assigned_to=request.user) |
            Q(assigned_to__isnull=True)
        )

    return render(request, "approvals/approval_list.html", {
        "approvals": approvals,
        "pending_count": approvals.count(),
        "recent_approvals": recent_approvals[:10],
    })


@login_required
@require_POST
def approval_decide(request, approval_id):
    if not request.user.is_staff and not request.user.is_superuser:
        return HttpResponseForbidden(
            "Only authorized staff members can decide approvals."
        )

    decision = request.POST.get("decision", "")
    comments = request.POST.get("comments", "").strip()

    try:
        approval = get_object_or_404(Approval, pk=approval_id)

        execution = resolve_approval(
            approval_id=approval_id,
            user=request.user,
            decision=decision,
            comments=comments,
        )

        if decision == "approved":
            record_audit(
                request.user,
                "approval_approved",
                f"Approved workflow: {execution.workflow.name}",
                "Approval",
                approval.pk,
                {"comments": comments},
            )

        elif decision == "rejected":
            record_audit(
                request.user,
                "approval_rejected",
                f"Rejected workflow: {execution.workflow.name}",
                "Approval",
                approval.pk,
                {"comments": comments},
            )

        # Notify the workflow initiator
        if decision in ("approved", "rejected"):
            initiator = execution.initiated_by

            if initiator and initiator != request.user:
                create_notification(
                    recipient=initiator,
                    title=(
                        "Approval Approved"
                        if decision == "approved"
                        else "Approval Rejected"
                    ),
                    message=(
                        f"Your workflow '{execution.workflow.name}' "
                        f"was {decision}."
                    ),
                    notification_type=(
                        "approval_approved"
                        if decision == "approved"
                        else "approval_rejected"
                    ),
                    related_url=reverse(
                        "workflows:execution_detail",
                        kwargs={"execution_id": execution.pk},
                    ),
                )

        messages.success(
            request,
            "The approval decision was recorded and the workflow resumed.",
        )

        return redirect(
            "workflows:execution_detail",
            execution_id=execution.pk,
        )

    except Approval.DoesNotExist:
        messages.error(request, "Approval request was not found.")

    except PermissionError as error:
        messages.error(request, str(error))

    except ValueError as error:
        messages.error(request, str(error))

    return redirect("workflows:approval_list")


# =========================================================
# TASK MANAGEMENT
# =========================================================

@login_required
def task_list(request):
    tasks = Task.objects.select_related(
        "assigned_to",
        "created_by",
    )

    is_manager = request.user.is_staff or request.user.is_superuser

    if not is_manager:
        tasks = tasks.filter(assigned_to=request.user)

    context = {
        "tasks": tasks,
        "total_tasks": tasks.count(),
        "pending_tasks": tasks.filter(status="pending").count(),
        "in_progress_tasks": tasks.filter(status="in_progress").count(),
        "completed_tasks": tasks.filter(status="completed").count(),
        "team_members": User.objects.filter(
            is_active=True
        ).order_by("username"),
        "is_manager": is_manager,
    }

    return render(request, "workflows/task_list.html", context)


@login_required
def task_create(request):
    if not request.user.is_staff and not request.user.is_superuser:
        return HttpResponseForbidden(
            "Only authorized staff members can create and assign tasks."
        )

    team_members = User.objects.filter(
        is_active=True
    ).order_by("username")

    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        assigned_to_id = request.POST.get("assigned_to", "").strip()
        priority = request.POST.get("priority", "medium")
        due_date_value = request.POST.get("due_date", "").strip()

        if not title:
            messages.error(request, "Task title is required.")
            return redirect("workflows:task_create")

        if priority not in dict(Task.PRIORITY_CHOICES):
            messages.error(request, "Invalid task priority.")
            return redirect("workflows:task_create")

        due_date = None

        if due_date_value:
            due_date = parse_date(due_date_value)

            if due_date is None:
                messages.error(request, "Please enter a valid due date.")
                return redirect("workflows:task_create")

        assigned_to = None

        if assigned_to_id:
            assigned_to = get_object_or_404(
                User,
                pk=assigned_to_id,
                is_active=True,
            )

        task = Task.objects.create(
            title=title,
            description=description,
            assigned_to=assigned_to,
            created_by=request.user,
            priority=priority,
            due_date=due_date,
        )

        record_audit(
            request.user,
            "task_created",
            f"Created task: {task.title}",
            "Task",
            task.pk,
            {
                "assigned_to": (
                    assigned_to.username if assigned_to else None
                ),
                "priority": task.priority,
            },
        )

        # Notify the assigned team member
        if assigned_to and assigned_to != request.user:
            create_notification(
                recipient=assigned_to,
                title="New Task Assigned",
                message=f"You have been assigned the task: {task.title}",
                notification_type="task_assigned",
                related_url=reverse("workflows:task_list"),
            )

        messages.success(request, "Task created successfully.")
        return redirect("workflows:task_list")

    return render(request, "workflows/task_form.html", {
        "team_members": team_members,
    })


@login_required
@require_POST
def task_update(request, task_id):
    task = get_object_or_404(Task, pk=task_id)

    is_manager = request.user.is_staff or request.user.is_superuser

    if not is_manager and task.assigned_to_id != request.user.id:
        return HttpResponseForbidden(
            "You are not authorized to update this task."
        )

    new_status = request.POST.get("status", "")

    if new_status not in dict(Task.STATUS_CHOICES):
        messages.error(request, "Invalid task status.")
        return redirect("workflows:task_list")

    old_status = task.status
    task.status = new_status

    if new_status == "completed":
        task.completed_at = timezone.now()
    else:
        task.completed_at = None

    task.save(update_fields=["status", "completed_at"])

    record_audit(
        request.user,
        "task_updated",
        f"Updated task '{task.title}' from {old_status} to {new_status}.",
        "Task",
        task.pk,
        {
            "old_status": old_status,
            "new_status": new_status,
        },
    )

    # Notify the task creator and assigned user
    if old_status != new_status:
        recipients = {}

        if task.created_by and task.created_by != request.user:
            recipients[task.created_by.pk] = task.created_by

        if task.assigned_to and task.assigned_to != request.user:
            recipients[task.assigned_to.pk] = task.assigned_to

        for recipient in recipients.values():
            create_notification(
                recipient=recipient,
                title="Task Status Updated",
                message=(
                    f"Task '{task.title}' status changed "
                    f"from {old_status} to {new_status}."
                ),
                notification_type="task_updated",
                related_url=reverse("workflows:task_list"),
            )

    messages.success(request, "Task status updated successfully.")
    return redirect("workflows:task_list")


# =========================================================
# WORKSPACE SECTIONS
# =========================================================

@login_required
def workspace_section(request, section):

    if section == "tasks":
        return redirect("workflows:task_list")

    elif section == "executions":
        records = WorkflowExecution.objects.select_related(
            "workflow",
            "initiated_by",
        ).all()

        if not request.user.is_staff and not request.user.is_superuser:
            records = records.filter(initiated_by=request.user)

        context = {
            "page_title": "Executions",
            "page_description": "Monitor workflow runs and their results.",
            "items": records[:50],
        }

    elif section == "team":
        if not request.user.is_staff and not request.user.is_superuser:
            return HttpResponseForbidden(
                "Only authorized staff members can view the team."
            )

        context = {
            "page_title": "Team",
            "page_description": "View active ORBIT workspace accounts.",
            "items": User.objects.filter(
                is_active=True
            ).order_by("username"),
        }

    elif section == "settings":
        context = {
            "page_title": "Settings",
            "page_description": "Your ORBIT account information.",
            "items": [],
        }

    else:
        raise Http404("Workspace page not found.")

    context["section"] = section

    return render(
        request,
        "workflows/section_page.html",
        context,
    )

# =========================================================
# NOTIFICATION MANAGEMENT
# =========================================================

@login_required
def notification_list(request):
    notifications = Notification.objects.filter(
        recipient=request.user
    ).order_by("-created_at")

    unread_count = notifications.filter(is_read=False).count()

    return render(
        request,
        "workflows/notification_list.html",
        {
            "notifications": notifications,
            "unread_count": unread_count,
        },
    )


@login_required
@require_POST
def notification_mark_read(request, notification_id):
    notification = get_object_or_404(
        Notification,
        pk=notification_id,
        recipient=request.user,
    )

    notification.is_read = True
    notification.save(update_fields=["is_read"])

    messages.success(request, "Notification marked as read.")

    return redirect("workflows:notification_list")
