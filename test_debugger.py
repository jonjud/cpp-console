import unittest

from debugger import (decode_mi_stream, interrupt_decision, parse_mi_state,
                      parse_mi_result, parse_mi_stop_location)


class GDBMIParserTests(unittest.TestCase):
    def test_interrupt_during_startup_is_queued(self):
        self.assertEqual(interrupt_decision("Starting"), "queue")

    def test_interrupt_while_running_is_sent(self):
        self.assertEqual(interrupt_decision("Running"), "send")

    def test_duplicate_interrupt_is_ignored(self):
        self.assertEqual(interrupt_decision("Running", pending=True), "pending")

    def test_interrupt_is_unavailable_when_paused_or_exited(self):
        self.assertEqual(interrupt_decision("Paused"), "unavailable")
        self.assertEqual(interrupt_decision("Exited"), "unavailable")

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

    def test_tokenized_breakpoint_result(self):
        result = parse_mi_result('12^done,bkpt={number="3",type="breakpoint",line="8"}')
        self.assertEqual(result["token"], 12)
        self.assertEqual(result["result"], "done")
        self.assertEqual(result["breakpoint_number"], "3")

    def test_tokenized_error_result(self):
        result = parse_mi_result('7^error,msg="No source file"')
        self.assertEqual(result["token"], 7)
        self.assertEqual(result["result"], "error")

    def test_unrelated_mi_record_is_not_a_command_result(self):
        self.assertIsNone(parse_mi_result('*running,thread-id="all"'))

    def test_stop_location_extracts_source_and_line(self):
        record = r'*stopped,reason="end-stepping-range",frame={addr="0x401234",func="add",args=[{name="a",value="20"},{name="b",value="22"}],file="main.cpp",fullname="C:\\work\\main.cpp",line="17"}'
        location = parse_mi_stop_location(record)
        self.assertEqual(location["line"], 17)
        self.assertTrue(location["path"].endswith("main.cpp"))

    def test_stop_without_frame_has_no_location(self):
        self.assertIsNone(parse_mi_stop_location('*stopped,reason="exited-normally"'))


class ShortcutLayoutTests(unittest.TestCase):
    def test_virtual_key_shortcuts(self):
        from types import SimpleNamespace
        from main import CppConsole
        event = SimpleNamespace(keycode=83, keysym_num=0xE2D, keysym="Thai_something")
        self.assertEqual(CppConsole._shortcut_letter_from_event(event), "S")

    def test_physical_scan_code_shortcuts(self):
        from types import SimpleNamespace
        from main import CppConsole
        event = SimpleNamespace(keycode=31, keysym_num=0xE2D, keysym="Thai_something")
        self.assertEqual(CppConsole._shortcut_letter_from_event(event), "S")

    def test_ascii_keysym_fallback(self):
        from types import SimpleNamespace
        from main import CppConsole
        event = SimpleNamespace(keycode=0, keysym_num=ord("O"), keysym="o")
        self.assertEqual(CppConsole._shortcut_letter_from_event(event), "O")


if __name__ == "__main__":
    unittest.main()
