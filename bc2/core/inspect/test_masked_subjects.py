import json
from unittest.mock import patch

from openai.types.responses import ResponseInputText

from ..common.context import Context
from ..common.datafile import DataType, load_data_file
from ..common.name_map import IdToMaskMap, IdToNameMap, NameToMaskMap
from ..common.text import RedactedText
from .masked_subjects import OpenAIMaskedSubjectsInspectConfig

masked_subjects_prompt = load_data_file(DataType.prompt, "subject_masks")


@patch("bc2.core.common.openai.OpenAI")
def test_inspect_subject_masks(openai_mock):
    cfg = OpenAIMaskedSubjectsInspectConfig.model_validate(
        {
            "engine": "inspect:subject_masks",
            "client": {
                "api_key": "abc123",
                "base_url": "http://openai.local",
            },
            "generator": {
                "model": "gpt-4o",
            },
        },
    )
    rt = RedactedText(
        (
            "[Subject 1] is first, then [Subject 2], "
            "then [Subject 3], then [Subject 1] again."
        ),
        "Leopold is first, then Pollock, then Abbott, then Poldy again.",
        "[]",
    )
    ctx = Context()

    openai_mock.return_value.responses.create.return_value.output_text = json.dumps(
        {
            "A": "Subject 1",
            "B": "Subject 2",
            "C": "Subject 3",
        }
    )
    openai_mock.return_value.responses.create.return_value.status = "completed"
    openai_mock.return_value.responses.create.return_value.usage = type(
        "Usage", (), {"output_tokens": 10}
    )()
    openai_mock.return_value.responses.create.return_value.incomplete_details = None
    openai_mock.return_value.responses.create.return_value.output_parsed = None
    openai_mock.return_value.responses.create.return_value.error = None

    result = cfg.driver(
        rt,
        ctx,
        subjects=IdToNameMap(
            {
                "A": "Leopold",
                "B": "Pollock",
                "C": "Abbott",
            }
        ),
    )
    assert result == rt
    assert ctx.masked_subjects == IdToMaskMap(
        {
            "A": "Subject 1",
            "B": "Subject 2",
            "C": "Subject 3",
        }
    )
    openai_mock.return_value.responses.create.assert_called_once_with(
        model="gpt-4o",
        max_output_tokens=None,
        store=False,
        input=[
            {
                "role": "system",
                "content": masked_subjects_prompt,
            },
            {
                "role": "user",
                "content": [
                    ResponseInputText.model_validate(
                        {
                            "type": "input_text",
                            "text": (
                                "[COLLECTION#1]\n"
                                "<Names>"
                                "<Name>"
                                "<ID>A</ID><RealName>Leopold</RealName>"
                                "</Name>"
                                "<Name>"
                                "<ID>B</ID><RealName>Pollock</RealName>"
                                "</Name>"
                                "<Name>"
                                "<ID>C</ID><RealName>Abbott</RealName>"
                                "</Name>"
                                "</Names>\n\n"
                                "[COLLECTION#2]\n"
                                "<Names>"
                                "<Name>"
                                "<RealName>Leopold</RealName>"
                                "<ReplacementText>Subject 1</ReplacementText>"
                                "</Name>"
                                "<Name>"
                                "<RealName>Pollock</RealName>"
                                "<ReplacementText>Subject 2</ReplacementText>"
                                "</Name>"
                                "<Name>"
                                "<RealName>Abbott</RealName>"
                                "<ReplacementText>Subject 3</ReplacementText>"
                                "</Name>"
                                "<Name>"
                                "<RealName>Poldy</RealName>"
                                "<ReplacementText>Subject 1</ReplacementText>"
                                "</Name>"
                                "</Names>\n\n"
                                "[NARRATIVE]\n"
                                "Leopold is first, then Pollock, then Abbott, "
                                "then Poldy again."
                            ),
                        }
                    )
                ],
            },
        ],
    )


@patch("bc2.core.common.openai.OpenAI")
def test_inspect_subject_masks_keeps_known_placeholders(openai_mock):
    """Known placeholders must reach the model even when the redactor emits
    them without delimiters, and must win over bracket-inferred masks."""
    cfg = OpenAIMaskedSubjectsInspectConfig.model_validate(
        {
            "engine": "inspect:subject_masks",
            "client": {
                "api_key": "abc123",
                "base_url": "http://openai.local",
            },
            "generator": {
                "model": "gpt-4o",
            },
        },
    )
    rt = RedactedText(
        "Accused 1 met [Witness 1] at [Store 1]. Later, [Suspect 1] left.",
        "Marcus Johnson met Jane Roe at Safeway. Later, Johnson left.",
        "[]",
    )
    ctx = Context()

    response = openai_mock.return_value.responses.create.return_value
    response.output_text = json.dumps({"s1": "Accused 1", "s2": "Witness 1"})
    response.status = "completed"
    response.usage = type("Usage", (), {"output_tokens": 10})()
    response.incomplete_details = None
    response.output_parsed = None
    response.error = None

    cfg.driver(
        rt,
        ctx,
        subjects=IdToNameMap({"s1": "Marcus Johnson", "s2": "Jane Roe"}),
        placeholders=NameToMaskMap(
            {"Marcus Johnson": "Accused 1", "Johnson": "Accused 1"}
        ),
    )

    sent = openai_mock.return_value.responses.create.call_args.kwargs["input"]
    text = sent[1]["content"][0].text
    collection2 = text.split("[COLLECTION#2]\n")[1].split("\n\n")[0]
    assert collection2 == (
        "<Names>"
        "<Name>"
        "<RealName>Marcus Johnson</RealName>"
        "<ReplacementText>Accused 1</ReplacementText>"
        "</Name>"
        "<Name>"
        "<RealName>Johnson</RealName>"
        "<ReplacementText>Accused 1</ReplacementText>"
        "</Name>"
        "<Name>"
        "<RealName>Jane Roe</RealName>"
        "<ReplacementText>Witness 1</ReplacementText>"
        "</Name>"
        "<Name>"
        "<RealName>Safeway</RealName>"
        "<ReplacementText>Store 1</ReplacementText>"
        "</Name>"
        "</Names>"
    )
    assert ctx.masked_subjects == IdToMaskMap({"s1": "Accused 1", "s2": "Witness 1"})
