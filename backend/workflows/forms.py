
from django import forms
from .models import Workflow, WorkflowStep


class WorkflowForm(forms.ModelForm):

    class Meta:
        model = Workflow
        fields = [
            "name",
            "description",
            "trigger_type",
            "status",
        ]

        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter workflow name",
            }),
            "description": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Describe what this workflow does",
            }),
            "trigger_type": forms.Select(attrs={
                "class": "form-control",
            }),
            "status": forms.Select(attrs={
                "class": "form-control",
            }),
        }


class WorkflowStepForm(forms.ModelForm):

    class Meta:
        model = WorkflowStep
        fields = [
            "name",
            "description",
            "action_type",
            "position",
            "configuration",
            "is_active",
        ]

        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter step name",
            }),
            "description": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Describe what this step does",
            }),
            "action_type": forms.Select(attrs={
                "class": "form-control",
            }),
            "position": forms.NumberInput(attrs={
                "class": "form-control",
                "min": 1,
                "placeholder": "Execution order",
            }),
            "configuration": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 6,
                "placeholder": '{\n    "key": "value"\n}',
            }),
            "is_active": forms.CheckboxInput(attrs={
                "class": "form-checkbox",
            }),
        }

    def clean_position(self):
        position = self.cleaned_data["position"]

        if position < 1:
            raise forms.ValidationError(
                "Step position must be at least 1."
            )

        return position
