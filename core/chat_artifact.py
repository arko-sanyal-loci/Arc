"""Request-scoped plain-text draft. No path, process, filesystem or network access."""
from dataclasses import dataclass
from hashlib import sha256

NAME = "arc_stage_text_draft"
SCHEMA = {"type":"function","function":{"name":NAME,
    "description":"Prepare one plain-text download for the user to review and save manually.",
    "parameters":{"type":"object","properties":{"text":{"type":"string"}},
                  "required":["text"],"additionalProperties":False}}}

@dataclass
class TextDraft:
    text: str | None = None

    def stage(self, args: dict) -> dict:
        if set(args) != {"text"} or not isinstance(args["text"],str):
            raise ValueError("expected only plain text")
        text = args["text"]
        if self.text is not None:
            raise ValueError("only one draft per request")
        if not text.strip() or len(text.encode("utf-8"))>6144 or any(
            (ord(c)<32 and c not in "\n\t\r") or ord(c)==127 for c in text):
            raise ValueError("invalid or oversized plain text")
        self.text = text
        return {"status":"draft staged; not saved"}

    def response(self) -> dict | None:
        if self.text is None:
            return None
        return {"name":"arc-draft.txt","mime":"text/plain","text":self.text,
                "sha256":sha256(self.text.encode("utf-8")).hexdigest()}
