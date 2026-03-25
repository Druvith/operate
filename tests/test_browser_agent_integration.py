from __future__ import annotations

import json

from operate.gemini_browser_agent import ScriptedPlanner, execute_run, find_element, prepare_profile_dir
from operate.exceptions import ModelError
from operate.models import (
    DecisionAction,
    PlannerDecision,
    PlannerRequest,
    RunConfig,
    RunMode,
    RunStatus,
)


def make_config(tmp_path, objective: str) -> RunConfig:
    return RunConfig(
        objective=objective,
        mode=RunMode.RUN,
        model="gemini-3-flash-preview",
        headless=True,
        fresh=True,
        isolated=True,
        cleanup_profile=False,
        profile_dir=tmp_path / "profile",
        artifact_dir=tmp_path / "artifacts",
        max_steps=10,
        timeout_ms=5_000,
    )


def test_navigation_flow(site_url, tmp_path):
    target_url = f"{site_url}/index.html"

    def decide(request: PlannerRequest) -> PlannerDecision:
        if request.snapshot.url == "about:blank":
            return PlannerDecision(
                rationale="Start at the home page.",
                action=DecisionAction.NAVIGATE,
                url=target_url,
            )
        link = find_element(request.snapshot, role="a", name_substring="contact form")
        if link is not None:
            return PlannerDecision(
                rationale="Follow the form link.",
                action=DecisionAction.CLICK,
                element_id=link.element_id,
            )
        return PlannerDecision(
            rationale="The form page is visible.",
            action=DecisionAction.FINISH,
            summary="Reached the contact form page.",
        )

    result = execute_run(
        config=make_config(tmp_path, "Open the contact form."),
        planner=ScriptedPlanner(decide),
    )
    assert result.status == RunStatus.SUCCESS
    assert "form" in result.summary.lower()


def test_form_submit_flow(site_url, tmp_path):
    target_url = f"{site_url}/form.html"

    def decide(request: PlannerRequest) -> PlannerDecision:
        snapshot = request.snapshot
        if snapshot.url == "about:blank":
            return PlannerDecision(
                rationale="Open the form fixture.",
                action=DecisionAction.NAVIGATE,
                url=target_url,
            )
        if "Submitted for Codex" in snapshot.text_excerpt:
            return PlannerDecision(
                rationale="Submission succeeded.",
                action=DecisionAction.FINISH,
                summary="Submitted the form successfully.",
            )
        name_input = find_element(snapshot, tag="input", name_substring="name")
        if name_input is not None and name_input.value != "Codex":
            return PlannerDecision(
                rationale="Fill the name field.",
                action=DecisionAction.TYPE,
                element_id=name_input.element_id,
                text="Codex",
            )
        button = find_element(snapshot, role="button", name_substring="submit")
        if button is not None:
            return PlannerDecision(
                rationale="Submit the form.",
                action=DecisionAction.CLICK,
                element_id=button.element_id,
            )
        return PlannerDecision(
            rationale="Wait for the result text.",
            action=DecisionAction.WAIT_FOR_TEXT,
            text="Submitted for Codex",
        )

    result = execute_run(
        config=make_config(tmp_path, "Fill and submit the form."),
        planner=ScriptedPlanner(decide),
    )
    assert result.status == RunStatus.SUCCESS
    assert result.final_title == "Contact Form"


def test_authenticated_flow(site_url, tmp_path):
    target_url = f"{site_url}/login.html"

    def decide(request: PlannerRequest) -> PlannerDecision:
        snapshot = request.snapshot
        if snapshot.url == "about:blank":
            return PlannerDecision(
                rationale="Open the login page.",
                action=DecisionAction.NAVIGATE,
                url=target_url,
            )
        if snapshot.title == "Login Fixture":
            username = find_element(snapshot, tag="input", name_substring="username")
            password = find_element(snapshot, tag="input", name_substring="password")
            login = find_element(snapshot, role="button", name_substring="login")
            if username and username.value != "demo":
                return PlannerDecision(
                    rationale="Fill the username first.",
                    action=DecisionAction.TYPE,
                    element_id=username.element_id,
                    text="demo",
                )
            if password and password.value != "swordfish":
                return PlannerDecision(
                    rationale="Fill the password second.",
                    action=DecisionAction.TYPE,
                    element_id=password.element_id,
                    text="swordfish",
                )
            if login:
                return PlannerDecision(
                    rationale="Submit the login form.",
                    action=DecisionAction.CLICK,
                    element_id=login.element_id,
                )
        if snapshot.title == "Dashboard" and "Project Atlas" not in snapshot.text_excerpt:
            projects = find_element(snapshot, role="button", name_substring="load projects")
            if projects is not None:
                return PlannerDecision(
                    rationale="Load the seeded projects.",
                    action=DecisionAction.CLICK,
                    element_id=projects.element_id,
                )
        if "Project Atlas" in snapshot.text_excerpt:
            return PlannerDecision(
                rationale="The dashboard data is visible.",
                action=DecisionAction.FINISH,
                summary="Logged in and loaded projects.",
            )
        return PlannerDecision(
            rationale="Wait for the dashboard transition.",
            action=DecisionAction.WAIT_FOR_URL,
            text="dashboard.html",
        )

    result = execute_run(
        config=make_config(tmp_path, "Log in and load the projects."),
        planner=ScriptedPlanner(decide),
    )
    assert result.status == RunStatus.SUCCESS
    assert result.final_title == "Dashboard"


def test_prepare_profile_dir_uses_default_child_for_implicit_root(tmp_path):
    profile_dir, cleanup_profile = prepare_profile_dir(
        profile_root=tmp_path / "profiles",
        profile_root_explicit=False,
        fresh=False,
        isolated=False,
    )
    assert profile_dir == tmp_path / "profiles" / "default"
    assert cleanup_profile is False


def test_prepare_profile_dir_uses_explicit_profile_path_verbatim(tmp_path):
    explicit_profile = tmp_path / "custom-profile"
    profile_dir, cleanup_profile = prepare_profile_dir(
        profile_root=explicit_profile,
        profile_root_explicit=True,
        fresh=False,
        isolated=False,
    )
    assert profile_dir == explicit_profile
    assert cleanup_profile is False


def test_prepare_profile_dir_creates_temp_profile_for_fresh_runs(tmp_path):
    profile_root = tmp_path / "profiles"
    profile_dir, cleanup_profile = prepare_profile_dir(
        profile_root=profile_root,
        profile_root_explicit=True,
        fresh=True,
        isolated=False,
    )
    assert profile_dir.parent == profile_root
    assert profile_dir.name.startswith("operate-")
    assert cleanup_profile is True


def test_failure_result_preserves_last_page_metadata(site_url, tmp_path):
    target_url = f"{site_url}/index.html"

    def decide(request: PlannerRequest) -> PlannerDecision:
        if request.snapshot.url == "about:blank":
            return PlannerDecision(
                rationale="Open the fixture page first.",
                action=DecisionAction.NAVIGATE,
                url=target_url,
            )
        return PlannerDecision(
            rationale="Trigger a browser failure with a missing element.",
            action=DecisionAction.CLICK,
            element_id="op-missing",
        )

    result = execute_run(
        config=make_config(tmp_path, "Open the fixture and click a missing element."),
        planner=ScriptedPlanner(decide),
    )

    assert result.status == RunStatus.FAILURE
    assert result.final_url == target_url
    assert result.final_title == "Fixture Home"

    payload = json.loads(result.artifact_path.read_text())
    assert payload["result"]["final_url"] == target_url
    assert payload["result"]["final_title"] == "Fixture Home"


def test_success_artifact_includes_run_finished_event(site_url, tmp_path):
    target_url = f"{site_url}/index.html"

    def decide(request: PlannerRequest) -> PlannerDecision:
        if request.snapshot.url == "about:blank":
            return PlannerDecision(
                rationale="Open the fixture home page.",
                action=DecisionAction.NAVIGATE,
                url=target_url,
            )
        return PlannerDecision(
            rationale="The objective is complete.",
            action=DecisionAction.FINISH,
            summary="Reached the fixture home page.",
        )

    result = execute_run(
        config=make_config(tmp_path, "Open the fixture home page."),
        planner=ScriptedPlanner(decide),
    )

    payload = json.loads(result.artifact_path.read_text())
    assert payload["events"][-1]["kind"] == "run.finished"
    assert payload["events"][-1]["message"] == "Reached the fixture home page."
    assert payload["events"][-1]["data"]["artifact_path"] == str(result.artifact_path)


def test_failure_result_preserves_planner_retry_count(tmp_path):
    def decide(_request: PlannerRequest) -> PlannerDecision:
        raise ModelError("Gemini returned an invalid planner response.")

    result = execute_run(
        config=make_config(tmp_path, "Fail after exhausting planner retries."),
        planner=ScriptedPlanner(decide),
    )

    assert result.status == RunStatus.FAILURE
    assert result.retry_count == 2

    payload = json.loads(result.artifact_path.read_text())
    assert payload["result"]["retry_count"] == 2
    assert [event["kind"] for event in payload["events"]].count("planner.retry") == 2
