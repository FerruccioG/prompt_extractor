import unittest
from tools.semantic.source_span_rules import *

class BoundaryTests(unittest.TestCase):

    def test_complete_ascii_quote(self):

        text = '"Write a report."'

        self.assertEqual(
            quoted_block(text, 0, len(text)),
            (0, len(text))
        )

    def test_complete_curly_quote(self):

        text = '“Write a report.”'

        self.assertEqual(
            quoted_block(text, 0, len(text)),
            (0, len(text))
        )

    def test_missing_closing_quote(self):

        text = '"Write a report.'

        self.assertIsNone(
            quoted_block(text, 0, len(text))
        )

    def test_unquoted_instruction(self):

        text = 'Write a report.'

        self.assertIsNone(
            quoted_block(text, 0, len(text))
        )

    def test_multiple_closing_boundaries(self):

        text = '"Write a report."\n"Create a table."'

        self.assertIsNone(
            quoted_block(text, 0, len(text))
        )

    def test_numbered_independent_prompts(self):

        text = (
            '1. First\n'
            '"Write a report."\n'
            '2. Second\n'
            '"Create a table."\n'
            '@author'
        )

        rows = numbered_quoted_proposals(
            text,
            fixture(text)
        )

        self.assertEqual(len(rows), 2)

        self.assertEqual(
            rows[0]["source_text"],
            '"Write a report."'
        )

    def test_single_numbered_pair_abstains(self):

        text = '1. First\n"Write a report."'

        self.assertEqual(
            numbered_quoted_proposals(
                text,
                fixture(text)
            ),
            []
        )

    def test_explicit_marker(self):

        text = 'Prompt:\n"Write a report."'

        rows = explicit_marker_proposals(
            text,
            fixture(text)
        )

        self.assertEqual(len(rows), 1)

    def test_explanation_excluded(self):

        text = (
            'Prompt:\n'
            '“Write a report.”\n'
            'Why it works:\n'
            'It improves clarity.'
        )

        rows = explicit_marker_proposals(
            text,
            fixture(text)
        )

        self.assertEqual(
            rows[0]["source_text"],
            '“Write a report.”'
        )

    def test_multiline_quote(self):

        text = (
            'Prompt:\n'
            '“Think carefully.\n'
            'Explain your findings.”\n'
            'Why it works:\n'
            'Better analysis.'
        )

        rows = explicit_marker_proposals(
            text,
            fixture(text)
        )

        self.assertEqual(
            rows[0]["source_text"],
            '“Think carefully.\n'
            'Explain your findings.”'
        )

    def test_marker_without_body(self):

        text = 'Prompt:\n@author'

        self.assertEqual(
            explicit_marker_proposals(
                text,
                fixture(text)
            ),
            []
        )

    def test_instruction_only_abstains(self):

        text = 'Write a report.'

        self.assertEqual(
            explicit_marker_proposals(
                text,
                fixture(text)
            ),
            []
        )

    def test_complete_structured_template(self):

        text = (
            'Title\n'
            '# ROLE:\nAnalyst\n'
            '# TASK:\nAnalyze data\n'
            '# STEPS:\n1. Inspect\n2. Report\n'
            '# RULES:\nBe precise\n'
            '# INFORMATION ABOUT ME:\n[Context]\n'
            '# OUTPUT FORMAT:\nTable\n'
            '@author'
        )

        rows = structured_proposals(
            text,
            fixture(text)
        )

        self.assertEqual(len(rows), 1)

        self.assertTrue(
            rows[0]["source_text"].startswith(
                '# ROLE:'
            )
        )

        self.assertNotIn(
            '@author',
            rows[0]["source_text"]
        )

    def test_incomplete_template_abstains(self):

        text = '# ROLE:\nAnalyst\n# TASK:\nAnalyze'

        self.assertEqual(
            structured_proposals(
                text,
                fixture(text)
            ),
            []
        )

    def test_empty_section_abstains(self):

        text = (
            '# ROLE:\n'
            '# TASK:\nAnalyze\n'
            '# STEPS:\nInspect\n'
            '# RULES:\nBe precise\n'
            '# INFORMATION ABOUT ME:\n[Context]\n'
            '# OUTPUT FORMAT:\nTable'
        )

        self.assertEqual(
            structured_proposals(
                text,
                fixture(text)
            ),
            []
        )

    def test_exact_coverage(self):

        text = 'Title\n"Write."\nFooter'

        proposal = make_proposal(
            text,
            6,
            14,
            "TEST",
            "Fixture"
        )

        coverage = partition(
            text,
            [proposal]
        )

        self.assertEqual(
            "".join(row["text"] for row in coverage),
            text
        )

    def test_no_proposals_preserves_source(self):

        text = 'Educational advice.'

        coverage = partition(text, [])

        self.assertEqual(
            coverage[0]["text"],
            text
        )

        self.assertEqual(
            coverage[0]["classification"],
            "unresolved_review"
        )

    def test_overlap_rejected(self):

        text = 'abcdefghij'

        first = make_proposal(
            text, 0, 6, "TEST", "Fixture"
        )

        second = make_proposal(
            text, 4, 9, "TEST", "Fixture"
        )

        with self.assertRaises(RuntimeError):
            partition(text, [first, second])

    def test_unicode_offsets(self):

        text = 'é🙂“Prompt.”'

        proposal = make_proposal(
            text, 2, len(text), "TEST", "Fixture"
        )

        self.assertEqual(
            proposal["source_text"],
            '“Prompt.”'
        )

        self.assertEqual(
            "".join(
                row["text"]
                for row in partition(
                    text, [proposal]
                )
            ),
            text
        )

    def test_mutated_proposal_rejected(self):

        text = 'Original text'

        proposal = make_proposal(
            text, 0, 8, "TEST", "Fixture"
        )

        proposal["source_text"] = "Modified"

        with self.assertRaises(RuntimeError):
            partition(text, [proposal])

class StageATests(unittest.TestCase):

    def check_body(self, source, expected):

        spans = stage_a_spans(source)

        self.assertEqual(len(spans), 1)

        start, end = spans[0]

        self.assertEqual(
            source[start:end],
            expected
        )

    def test_01_numbered_prompt(self):

        self.check_body(
            '4. Prompt\n"Build me a plan."',
            '"Build me a plan."'
        )

    def test_02_numbered_suffix(self):

        self.check_body(
            'PROMPT 02\n"Create a plan."',
            '"Create a plan."'
        )

    def test_03_copy_marker(self):

        self.check_body(
            'Copy this into ChatGPT:\n'
            '“You are an expert.”',
            '“You are an expert.”'
        )

    def test_04_inline_paste(self):

        self.check_body(
            'Paste to ChatGPT: '
            '"Before you answer, ask me."',
            '"Before you answer, ask me."'
        )

    def test_05_multiline_body(self):

        self.check_body(
            'PROMPT 03\n'
            '"Create a plan.\nInclude steps."',
            '"Create a plan.\nInclude steps."'
        )

    def test_06_footer_excluded(self):

        self.check_body(
            '4. Prompt\n'
            '"Build a schedule."\n'
            '@creator\nSwipe',
            '"Build a schedule."'
        )

    def test_07_swipe_excluded(self):

        self.check_body(
            'Paste to ChatGPT: '
            '"Help me write."\n<<< Swipe',
            '"Help me write."'
        )

    def test_08_newline_excluded(self):

        self.check_body(
            'PROMPT 01\n"Write a story."\n',
            '"Write a story."'
        )

    def test_09_unquoted_abstention(self):

        self.assertEqual(
            stage_a_spans(
                "4. Prompt\nBuild me a plan."
            ),
            []
        )

    def test_10_unclosed_quote(self):

        self.assertEqual(
            stage_a_spans(
                'PROMPT 02\n"Create a plan.'
            ),
            []
        )

    def test_11_educational_example(self):

        self.assertEqual(
            stage_a_spans(
                'Example of a bad prompt\n'
                '4. Prompt\n"Write something."'
            ),
            []
        )

    def test_12_multiple_markers(self):

        self.assertEqual(
            stage_a_spans(
                '4. Prompt\n"Write a plan."\n'
                '5. Prompt\n"Create a story."'
            ),
            []
        )

    def test_13_canonical_unchanged(self):

        self.assertEqual(
            stage_a_spans(
                'Prompt:\n"Build me a plan."'
            ),
            []
        )

    def test_14_non_instruction_quote(self):

        self.assertEqual(
            stage_a_spans(
                '4. Prompt\n"Wonderful!"'
            ),
            []
        )

    def test_15_ambiguous_closing(self):

        self.assertEqual(
            stage_a_spans(
                '4. Prompt\n'
                '"Build a plan."\n'
                '"Write another plan."'
            ),
            []
        )

    def test_16_unicode_preservation(self):

        self.check_body(
            '4. Prompt\n'
            '“Write about café, €100 and [goal].”',
            '“Write about café, €100 and [goal].”'
        )
