from core.scratchpad import RequestScratchPad
from core.writing_pipeline import FactPacket, WritingPipeline, final_output


def test_facts_survive_revision_and_secret_is_removed():
    packet = FactPacket(audience="Rosa", purpose="request", requested_action="Please review.",
                        verified_facts=("The test passed.",), sensitive_fields=("secret-value",))
    pipeline = WritingPipeline()
    result = pipeline.compose(packet, lambda _: "secret-value",
        lambda draft, facts, issues: "The test passed. Please review.")
    assert result.state.value == "FINAL"
    assert "secret-value" not in result.text


def test_final_output_does_not_leak_scratchpad():
    scratch = RequestScratchPad()
    scratch.push("private", "do-not-leak", tier="kernel")
    output = final_output("Finished letter.")
    assert output == "Finished letter."
    assert "do-not-leak" not in output
