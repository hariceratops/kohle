"""Pure — `encode_value` and `decode_value` in `kohle/infrastructure/model_serde.py`.

Issue 138. Design `dev/design/undo-delete-edit.md` §3.4, §17.1.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 138", strict=True)
def test_model_serde_placeholder() -> None:
    # TODO(issue 138): every metadata column round-trips; "" vs NULL; date decodes; Decimal keeps its scale; datetime is not date, bool is not int; both deserializers go through decode_value.
    raise NotImplementedError
