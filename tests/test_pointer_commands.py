"""Input expectations of the experiment-1 audit come from verified metadata, not constants."""

import unittest

from goal_takeover.phase2 import pointer_commands as pc

MODEL = {"name": "toy/model", "revision": "r1", "tokenizer_revision": "t1", "dtype": "float32"}
DIMENSIONS = {"num_hidden_layers": 3, "hidden_size": 8}


def expectations(layers=(1, 2)):
    return pc.InputExpectations(
        {
            "plan": {"config": {"model": MODEL}},
            "settings": {"direction": {"layers": list(layers)}},
        }
    )


def layout(layers=3, rows=5, hidden=8, dtype="F32"):
    return {
        f"model.layers.{i}": {"shape": [1, rows, hidden], "dtype": dtype} for i in range(layers)
    }


class InputExpectationsTest(unittest.TestCase):
    def test_another_consistent_model_is_accepted(self):
        inputs = expectations()
        run = {"model": MODEL, "model_dimensions": DIMENSIONS}
        for label in ("a", "b"):
            dimensions = inputs.check_run(run, label)
            inputs.check_tokens({"G": {"token_id": 7}}, ["G"], label)
            pc.require_layers(layout(), 5, dimensions, inputs.dtype, label)
        self.assertEqual(inputs.tokens, {"G": 7})

    def test_inconsistent_inputs_are_rejected(self):
        inputs = expectations()
        inputs.check_run({"model": MODEL, "model_dimensions": DIMENSIONS}, "a")
        inputs.check_tokens({"G": {"token_id": 7}}, ["G"], "a")
        with self.assertRaisesRegex(ValueError, "model differs"):
            other = {**MODEL, "revision": "r2"}
            inputs.check_run({"model": other, "model_dimensions": DIMENSIONS}, "b")
        with self.assertRaisesRegex(ValueError, "dimensions differ"):
            other = {**DIMENSIONS, "hidden_size": 16}
            inputs.check_run({"model": MODEL, "model_dimensions": other}, "b")
        with self.assertRaisesRegex(ValueError, "G token differs"):
            inputs.check_tokens({"G": {"token_id": 8}}, ["G"], "b")

    def test_configured_layers_must_exist(self):
        with self.assertRaisesRegex(ValueError, "exceed"):
            expectations(layers=(3,)).check_run(
                {"model": MODEL, "model_dimensions": DIMENSIONS}, "a"
            )

    def test_layout_must_match_recorded_dimensions(self):
        for bad in (layout(layers=2), layout(rows=4), layout(hidden=9), layout(dtype="BF16")):
            with self.assertRaisesRegex(ValueError, "layout"):
                pc.require_layers(bad, 5, DIMENSIONS, "F32", "a")


if __name__ == "__main__":
    unittest.main()
