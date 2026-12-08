import unittest

from debugger import decode_mi_stream, parse_mi_state


class GDBMIParserTests(unittest.TestCase):
    def test_running_record(self):
        self.assertEqual(parse_mi_state("*running,thread-id=\"all\""), "Running")

    def test_breakpoint_stop_is_paused(self):
        self.assertEqual(
            parse_mi_state('*stopped,reason="breakpoint-hit",bkptno="1"'),
            "Paused",
        )

    def test_step_stop_is_paused(self):
        self.assertEqual(
            parse_mi_state('*stopped,reason="end-stepping-range"'),
            "Paused",
        )

    def test_normal_exit_is_exited(self):
        self.assertEqual(
            parse_mi_state('*stopped,reason="exited-normally"'),
            "Exited",
        )

    def test_thread_group_exit_is_exited(self):
        self.assertEqual(
            parse_mi_state('=thread-group-exited,id="i1",exit-code="0"'),
            "Exited",
        )

    def test_unrelated_record_has_no_state(self):
        self.assertIsNone(parse_mi_state('=thread-created,id="2",group-id="i1"'))

    def test_console_stream_is_decoded(self):
        self.assertEqual(decode_mi_stream('~"Reading symbols\\n"'), "Reading symbols\n")

    def test_inferior_stream_is_decoded(self):
        self.assertEqual(decode_mi_stream('@"Hello\\n"'), "Hello\n")

    def test_non_stream_record_returns_none(self):
        self.assertIsNone(decode_mi_stream('*running,thread-id="all"'))

    def test_breakpoint_insert_result_contains_number(self):
        from debugger import parse_mi_breakpoint
        self.assertEqual(
            parse_mi_breakpoint('^done,bkpt={number="2",type="breakpoint",line="12"}'),
            "2",
        )

    def test_non_breakpoint_result_returns_none(self):
        from debugger import parse_mi_breakpoint
        self.assertIsNone(parse_mi_breakpoint('^running'))

    def test_breakpoint_error_returns_none(self):
        from debugger import parse_mi_breakpoint
        self.assertIsNone(parse_mi_breakpoint('^error,msg="No source file named x.cpp"'))


if __name__ == "__main__":
    unittest.main()
