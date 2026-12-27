from yuno.agent import JSONStringFieldStream


def test_extracts_json_string_across_chunks():
    parser = JSONStringFieldStream()
    output = "".join(
        parser.feed(c) for c in ['{"res', 'ponse": "Hello \\"', "world\\n", 'next", "actions": []}']
    )
    assert output == 'Hello "world\nnext'


def test_decodes_unicode_escape():
    parser = JSONStringFieldStream()
    output = "".join(parser.feed(c) for c in ['{"response":"caf', '\\u00e9"}'])
    assert output == "café"


def test_does_not_leak_other_json_fields():
    parser = JSONStringFieldStream()
    output = "".join(parser.feed(c) for c in ['{"actions":[{"title":"secret"}],"response":"safe"}'])
    assert output == "safe"


def test_parser_handles_escaped_quote_and_split_backslash():
    parser = JSONStringFieldStream()
    chunks = ['{"response":"Use ', "\\", '"carefully\\nnext"}']
    assert "".join(parser.feed(c) for c in chunks) == 'Use "carefully\nnext'
