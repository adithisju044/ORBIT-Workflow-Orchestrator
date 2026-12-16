
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.utils import timezone

from workflows.models import (
    Workflow,
    WorkflowExecution,
    Approval,
    StepExecution,
)


@login_required
def dashboard(request):
    context = {
        "active_workflows": Workflow.objects.filter(
            status="active"
        ).count(),

        "executions_today": WorkflowExecution.objects.filter(
            created_at__date=timezone.localdate()
        ).count(),

        "pending_approvals": Approval.objects.filter(
            status="pending"
        ).count(),

        "success_rate": get_success_rate(),
    }

    return render(request, "analytics/dashboard.html", context)


def get_success_rate():
    completed = WorkflowExecution.objects.filter(
        status__in=["success", "failed"]
    )

    total = completed.count()

    if total == 0:
        return 0

    successful = completed.filter(status="success").count()

    return round((successful / total) * 100)


@login_required
def analytics_dashboard(request):
    workflows = Workflow.objects.all()
    executions = WorkflowExecution.objects.all()
    approvals = Approval.objects.all()
    steps = StepExecution.objects.all()

    total_executions = executions.count()
    successful = executions.filter(status="success").count()
    failed = executions.filter(status="failed").count()
    pending = executions.filter(
        status__in=["pending", "running", "waiting_approval"]
    ).count()

    completed = successful + failed

    success_rate = (
        round((successful / completed) * 100)
        if completed else 0
    )

    workflow_performance = workflows.annotate(
        total_runs=Count("executions", distinct=True),
        successful_runs=Count(
            "executions",
            filter=Q(executions__status="success"),
            distinct=True,
        ),
        failed_runs=Count(
            "executions",
            filter=Q(executions__status="failed"),
            distinct=True,
        ),
    ).order_by("-total_runs")

    recent_executions = executions.select_related(
        "workflow", "initiated_by"
    ).order_by("-created_at")[:10]

    context = {
        "total_workflows": workflows.count(),
        "active_workflows": workflows.filter(status="active").count(),
        "draft_workflows": workflows.filter(status="draft").count(),
        "paused_workflows": workflows.filter(status="paused").count(),

        "total_executions": total_executions,
        "successful_executions": successful,
        "failed_executions": failed,
        "pending_executions": pending,
        "success_rate": success_rate,

        "total_approvals": approvals.count(),
        "pending_approvals": approvals.filter(status="pending").count(),
        "approved_approvals": approvals.filter(status="approved").count(),
        "rejected_approvals": approvals.filter(status="rejected").count(),

        "total_steps": steps.count(),
        "successful_steps": steps.filter(status="success").count(),
        "failed_steps": steps.filter(status="failed").count(),

        "workflow_performance": workflow_performance,
        "recent_executions": recent_executions,
    }

    return render(
        request,
        "analytics/analytics.html",
        context
    )
