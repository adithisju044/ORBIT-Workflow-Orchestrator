
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from .models import (
    Workflow,
    WorkflowExecution,
    StepExecution,
    Approval,
    Notification,
)


# =========================================================
# START WORKFLOW
# =========================================================

def start_workflow(workflow_id, user, input_data=None):
    workflow = Workflow.objects.get(id=workflow_id)

    if workflow.status != "active":
        raise ValueError("Only active workflows can be executed.")

    steps = list(
        workflow.steps.filter(is_active=True).order_by("position")
    )

    if not steps:
        raise ValueError("This workflow has no active steps.")

    execution = WorkflowExecution.objects.create(
        workflow=workflow,
        initiated_by=user,
        status="pending",
        input_data=input_data or {},
    )

    for step in steps:
        StepExecution.objects.create(
            execution=execution,
            workflow_step=step,
            step_name=step.name,
            action_type=step.action_type,
            status="pending",
            input_data=input_data or {},
        )

    return execution


# =========================================================
# CONDITION EVALUATION
# =========================================================

def evaluate_condition(configuration, input_data):
    field = configuration.get("field")
    operator = configuration.get("operator")
    expected = configuration.get("value")

    if not field:
        raise ValueError("Condition configuration requires a field.")

    if field not in input_data:
        return False

    actual = input_data[field]

    if operator == "equals":
        return actual == expected

    if operator == "not_equals":
        return actual != expected

    if operator == "greater_than":
        return float(actual) > float(expected)

    if operator == "less_than":
        return float(actual) < float(expected)

    if operator == "contains":
        return str(expected) in str(actual)

    if operator == "exists":
        return bool(actual)

    raise ValueError("Unsupported condition operator.")


# =========================================================
# EXECUTE WORKFLOW STEP
# =========================================================

def execute_step(step_execution, input_data):
    step = step_execution.workflow_step

    if step is None:
        raise ValueError("Workflow step no longer exists.")

    configuration = step.configuration or {}

    # CONDITION STEP
    if step.action_type == "condition":
        result = evaluate_condition(configuration, input_data)

        return {
            "action": "condition",
            "condition_result": result,
            "next_position": configuration.get(
                "true_next_position" if result
                else "false_next_position"
            ),
        }

    # APPROVAL STEP
    if step.action_type == "approval":
        approver = None

        approver_id = configuration.get("approver_id")
        approver_username = configuration.get("approver_username")

        if approver_id:
            approver = User.objects.get(pk=approver_id)

        elif approver_username:
            approver = User.objects.get(username=approver_username)

        approval, created = Approval.objects.get_or_create(
            step_execution=step_execution,
            defaults={
                "execution": step_execution.execution,
                "assigned_to": approver,
                "status": "pending",
            },
        )

        # NOTIFY APPROVERS ONLY WHEN A NEW APPROVAL IS CREATED
        if created:
            if approver:
                recipients = [approver]
            else:
                recipients = User.objects.filter(
                    is_active=True,
                    is_staff=True,
                ).exclude(
                    pk=step_execution.execution.initiated_by_id
                )

            for recipient in recipients:
                if recipient.is_active:
                    Notification.objects.create(
                        recipient=recipient,
                        title="New Approval Request",
                        message=(
                            f"Workflow "
                            f"'{step_execution.execution.workflow.name}' "
                            f"requires your approval."
                        ),
                        notification_type="approval_requested",
                        related_url="/workflows/approvals/",
                    )

        if approval.status == "pending":
            return {
                "action": "approval",
                "approval_id": approval.pk,
                "approval_status": "pending",
                "requires_approval": True,
                "note": "Waiting for an authorized manager decision.",
            }

        decision_key = (
            "approved_next_position"
            if approval.status == "approved"
            else "rejected_next_position"
        )

        return {
            "action": "approval",
            "approval_id": approval.pk,
            "approval_status": approval.status,
            "requires_approval": False,
            "next_position": configuration.get(
                decision_key,
                configuration.get("next_position"),
            ),
        }

    # OTHER ACTIONS
    return {
        "action": step.action_type,
        "recorded": True,
        "configuration": configuration,
        "note": "Action recorded. External integration is not yet enabled.",
        "next_position": configuration.get("next_position"),
    }


# =========================================================
# RUN WORKFLOW EXECUTION
# =========================================================

@transaction.atomic
def _run_execution_from(execution_id, start_index=0):
    execution = (
        WorkflowExecution.objects
        .select_for_update()
        .get(pk=execution_id)
    )

    if execution.status not in (
        "pending",
        "running",
        "waiting_approval",
    ):
        raise ValueError("This execution cannot be resumed.")

    step_executions = list(
        execution.step_executions
        .select_related("workflow_step")
        .order_by("workflow_step__position", "id")
    )

    positions = {
        item.workflow_step.position: index
        for index, item in enumerate(step_executions)
        if item.workflow_step
    }

    execution.status = "running"

    if execution.started_at is None:
        execution.started_at = timezone.now()

    execution.save(update_fields=["status", "started_at"])

    input_data = execution.input_data or {}
    index = start_index

    while index < len(step_executions):
        item = step_executions[index]

        if item.status in ("success", "skipped"):
            index += 1
            continue

        if item.status == "waiting_approval":
            execution.status = "waiting_approval"
            execution.save(update_fields=["status"])
            return execution

        item.status = "running"
        item.started_at = timezone.now()
        item.save(update_fields=["status", "started_at"])

        try:
            result = execute_step(item, input_data)

            if result.get("requires_approval"):
                item.status = "waiting_approval"
                item.output_data = result
                item.save(update_fields=["status", "output_data"])

                execution.status = "waiting_approval"
                execution.output_data = {
                    "status": "waiting_approval",
                    "approval_id": result["approval_id"],
                }

                execution.save(
                    update_fields=["status", "output_data"]
                )

                return execution

            next_position = result.get("next_position")

            item.output_data = result
            item.status = "success"
            item.completed_at = timezone.now()

            item.save(
                update_fields=[
                    "output_data",
                    "status",
                    "completed_at",
                ]
            )

            if next_position is not None:
                try:
                    target_index = positions[int(next_position)]
                except (ValueError, TypeError, KeyError):
                    raise ValueError(
                        "The configured branch position does not exist."
                    )

                if target_index <= index:
                    raise ValueError(
                        "Workflow branches must move forward."
                    )

                for skipped_item in step_executions[
                    index + 1:target_index
                ]:
                    if skipped_item.status == "pending":
                        skipped_item.status = "skipped"
                        skipped_item.save(update_fields=["status"])

                index = target_index

            else:
                index += 1

        except Exception as error:
            item.status = "failed"
            item.error_message = str(error)
            item.completed_at = timezone.now()

            item.save(
                update_fields=[
                    "status",
                    "error_message",
                    "completed_at",
                ]
            )

            for remaining_item in step_executions[index + 1:]:
                if remaining_item.status == "pending":
                    remaining_item.status = "skipped"
                    remaining_item.save(update_fields=["status"])

            execution.status = "failed"
            execution.completed_at = timezone.now()
            execution.output_data = {
                "status": "failed",
                "error": str(error),
            }

            execution.save(
                update_fields=[
                    "status",
                    "completed_at",
                    "output_data",
                ]
            )

            return execution

    execution.status = "success"
    execution.completed_at = timezone.now()
    execution.output_data = {
        "steps_recorded": len(step_executions),
        "status": "success",
    }

    execution.save(
        update_fields=[
            "status",
            "completed_at",
            "output_data",
        ]
    )

    return execution


# =========================================================
# EXECUTE WORKFLOW
# =========================================================

def execute_workflow(execution_id):
    execution = WorkflowExecution.objects.get(pk=execution_id)

    if execution.status != "pending":
        raise ValueError("This execution has already been started.")

    return _run_execution_from(execution_id, start_index=0)


# =========================================================
# RESOLVE APPROVAL
# =========================================================

def resolve_approval(approval_id, user, decision, comments=""):
    if decision not in ("approved", "rejected"):
        raise ValueError("Decision must be approved or rejected.")

    with transaction.atomic():
        approval = (
            Approval.objects
            .select_for_update()
            .select_related(
                "execution",
                "execution__initiated_by",
                "step_execution",
                "step_execution__workflow_step",
            )
            .get(pk=approval_id)
        )

        if approval.status != "pending":
            raise ValueError("This approval has already been decided.")

        if not user.is_authenticated or not (
            user.is_staff or user.is_superuser
        ):
            raise PermissionError(
                "Only an authorized manager can decide approvals."
            )

        if approval.execution.initiated_by_id == user.pk:
            raise PermissionError(
                "You cannot approve your own workflow request."
            )

        if (
            approval.assigned_to_id
            and approval.assigned_to_id != user.pk
            and not user.is_superuser
        ):
            raise PermissionError(
                "This approval is assigned to another manager."
            )

        step_execution = approval.step_execution
        workflow_step = step_execution.workflow_step

        if workflow_step is None:
            raise ValueError("The workflow step no longer exists.")

        approval.status = decision
        approval.comments = comments
        approval.decided_at = timezone.now()

        approval.save(
            update_fields=["status", "comments", "decided_at"]
        )

        step_execution.status = "success"
        step_execution.output_data = {
            "action": "approval",
            "approval_id": approval.pk,
            "decision": decision,
            "comments": comments,
        }

        step_execution.completed_at = timezone.now()

        step_execution.save(
            update_fields=[
                "status",
                "output_data",
                "completed_at",
            ]
        )

        step_executions = list(
            approval.execution.step_executions
            .select_related("workflow_step")
            .order_by("workflow_step__position", "id")
        )

        positions = {
            item.workflow_step.position: index
            for index, item in enumerate(step_executions)
            if item.workflow_step
        }

        current_index = positions.get(workflow_step.position)

        if current_index is None:
            raise ValueError("Approval step position was not found.")

        configuration = workflow_step.configuration or {}

        decision_key = (
            "approved_next_position"
            if decision == "approved"
            else "rejected_next_position"
        )

        next_position = configuration.get(
            decision_key,
            configuration.get("next_position"),
        )

        if next_position is None:
            target_index = current_index + 1

        else:
            try:
                target_index = positions[int(next_position)]
            except (ValueError, TypeError, KeyError):
                raise ValueError(
                    "The configured approval branch does not exist."
                )

        if target_index <= current_index:
            raise ValueError(
                "Approval branches must move forward."
            )

        for skipped_item in step_executions[
            current_index + 1:target_index
        ]:
            if skipped_item.status == "pending":
                skipped_item.status = "skipped"
                skipped_item.save(update_fields=["status"])

        execution_id = approval.execution_id

    return _run_execution_from(
        execution_id,
        start_index=target_index,
    )
