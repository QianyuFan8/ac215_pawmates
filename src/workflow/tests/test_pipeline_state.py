"""`run --wait` must exit 0 on a successful pipeline and non-zero on anything else.

The bug these pin down: `PipelineState` is an IntEnum, and Python 3.11 changed `IntEnum.__str__` to
`int.__str__`. So `str(job.state)` is `"4"`, not `"PipelineState.PIPELINE_STATE_SUCCEEDED"`, and the
original `"SUCCEEDED" in str(job.state)` was False for every run that succeeded -- `--wait` exited 1 on
success, and `status` printed bare numbers instead of state names.

The enum values here are the real ones from google-cloud-aiplatform, not invented constants.
"""
import pytest

import pipeline

PS = pytest.importorskip("google.cloud.aiplatform_v1.types").PipelineState


def test_the_sdk_really_does_stringify_to_a_number():
    """If this ever fails the platform behaviour changed; the fix below is then merely redundant."""
    assert str(PS.PIPELINE_STATE_SUCCEEDED) == "4"
    assert "SUCCEEDED" not in str(PS.PIPELINE_STATE_SUCCEEDED)


@pytest.mark.parametrize("state,name,label", [
    (PS.PIPELINE_STATE_SUCCEEDED, "PIPELINE_STATE_SUCCEEDED", "SUCCEEDED"),
    (PS.PIPELINE_STATE_FAILED, "PIPELINE_STATE_FAILED", "FAILED"),
    (PS.PIPELINE_STATE_CANCELLED, "PIPELINE_STATE_CANCELLED", "CANCELLED"),
    (PS.PIPELINE_STATE_CANCELLING, "PIPELINE_STATE_CANCELLING", "CANCELLING"),
    (PS.PIPELINE_STATE_RUNNING, "PIPELINE_STATE_RUNNING", "RUNNING"),
    (PS.PIPELINE_STATE_PENDING, "PIPELINE_STATE_PENDING", "PENDING"),
    (PS.PIPELINE_STATE_QUEUED, "PIPELINE_STATE_QUEUED", "QUEUED"),
    (PS.PIPELINE_STATE_PAUSED, "PIPELINE_STATE_PAUSED", "PAUSED"),
])
def test_every_state_is_named_from_the_enum(state, name, label):
    assert pipeline.state_name(state) == name
    assert pipeline.state_label(state) == label


@pytest.mark.parametrize("raw", [4, "4", PS.PIPELINE_STATE_SUCCEEDED,
                                 "PipelineState.PIPELINE_STATE_SUCCEEDED",
                                 "PIPELINE_STATE_SUCCEEDED"])
def test_success_is_recognised_however_the_sdk_spells_it(raw):
    """A bare int, the 3.11 string, the pre-3.11 string, and the enum itself."""
    assert pipeline.state_name(raw) == pipeline.SUCCEEDED


def test_an_unknown_state_is_passed_through_rather_than_claimed_as_success():
    assert pipeline.state_name("SOMETHING_NEW") == "SOMETHING_NEW"
    assert pipeline.state_name("SOMETHING_NEW") != pipeline.SUCCEEDED


# ---------------------------------------------------------------- do_run --wait
class FakeJob:
    """Only what do_run touches."""

    resource_name = "projects/1/locations/us-central1/pipelineJobs/scope-test"

    def __init__(self, state):
        self.state = state
        self.waited = False

    def submit(self, service_account=None):
        pass

    def wait(self):
        self.waited = True


@pytest.fixture
def run_with(monkeypatch, tmp_path):
    """do_run with the cloud replaced: compiles for real, submits nothing."""
    def _run(state):
        import sys
        import types
        job_box = {}

        fake_aip = types.SimpleNamespace(
            init=lambda **kw: None,
            PipelineJob=lambda **kw: job_box.setdefault("job", FakeJob(state)))
        fake_mod = types.ModuleType("google.cloud.aiplatform")
        fake_mod.init = fake_aip.init
        fake_mod.PipelineJob = fake_aip.PipelineJob
        # do_run does `from google.cloud import aiplatform`, which reads the attribute on the package once
        # the real module has been imported by any other test - sys.modules alone is not enough.
        import google.cloud
        monkeypatch.setitem(sys.modules, "google.cloud.aiplatform", fake_mod)
        monkeypatch.setattr(google.cloud, "aiplatform", fake_mod, raising=False)
        monkeypatch.setattr(pipeline, "credentials", lambda: (None, "fake"))

        a = pipeline.build_parser().parse_args(
            ["run", "--project", "p", "--region", "us-central1", "--bucket", "b",
             "--image", "img:1", "--out", str(tmp_path / "p.yaml"), "--wait"])
        return pipeline.do_run(a), job_box.get("job")
    return _run


def test_a_successful_run_exits_zero(run_with):
    """The reported bug: this returned 1, and run_pipeline.sh reported a failure for a pipeline that had
    just finished every step successfully."""
    code, job = run_with(PS.PIPELINE_STATE_SUCCEEDED)
    assert job.waited is True
    assert code == 0


@pytest.mark.parametrize("state", [PS.PIPELINE_STATE_FAILED, PS.PIPELINE_STATE_CANCELLED])
def test_a_failed_or_cancelled_run_exits_non_zero(run_with, state):
    code, _ = run_with(state)
    assert code == 1


def test_a_run_still_going_is_not_reported_as_success(run_with, capsys):
    """wait() returning while the state is RUNNING means a timeout, not a pass."""
    code, _ = run_with(PS.PIPELINE_STATE_RUNNING)
    assert code == 1
    assert "has not finished" in capsys.readouterr().out
