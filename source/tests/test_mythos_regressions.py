"""
    .. module:: test_mythos_regressions
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Regression tests for the Mythos Dec-2026 findings fixed in codecraftai-this-app.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>

    Tests that need a fresh process (activation, environment export, child processes) run small
    scripts in a subprocess with ``sys.executable`` so the singleton and ``os.environ`` state of the
    test process is never touched.
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2026, Code Craft AI LLC"
__credits__ = []


import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

from ccai.thisapp.context import Context

# NOTE: `ccai.thisapp.persona` is imported inside the tests rather than at module scope: test_persona
#       installs stub modules at import time and expects to be the first to import the persona module.


def _run_script(script: str, *, env_extra=None, cwd=None):
    """
        Run ``script`` in a fresh interpreter (same venv), return (returncode, stdout, stderr).
    """
    env = dict(os.environ)
    for key in list(env.keys()):
        if key.startswith("AM_"):
            del env[key]
    if env_extra is not None:
        env.update(env_extra)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run([sys.executable, "-B", "-c", textwrap.dedent(script)],
                          env=env, cwd=cwd, capture_output=True, text=True, timeout=120)
    rtnval = (proc.returncode, proc.stdout, proc.stderr)
    return rtnval


def _last_json_line(out: str):
    """
        Return the last line of ``out`` that holds a JSON object, decoded.
    """
    last = [ln for ln in out.splitlines() if ln.startswith("{")][-1]
    rtnval = json.loads(last)
    return rtnval


PARENT_THEN_CHILD = """
    import json, os, subprocess, sys, tempfile
    tmp = tempfile.mkdtemp()
    from ccai.thisapp.persona import establish_app_persona
    from ccai.thisapp.runtimevariables import resolve_runtime_variables, RuntimeVariables
    from ccai.thisapp.activation import activate_profile_command
    establish_app_persona(name="parent", logger_name="parent", log_basename="parent", presence_dir=tmp)
    resolve_runtime_variables()
    activate_profile_command()
    parent = {"job_id": RuntimeVariables.AM_JOB_ID, "starttime": str(RuntimeVariables.AM_STARTTIME),
              "output": RuntimeVariables.AM_OUTPUT_DIRECTORY}

    child_env = dict(os.environ)
    for name in CHILD_DROPS:
        child_env.pop(name, None)
    child = '''
    import json, tempfile
    tmp = tempfile.mkdtemp()
    from ccai.thisapp.persona import establish_app_persona
    from ccai.thisapp.runtimevariables import resolve_runtime_variables, RuntimeVariables
    from ccai.thisapp.activation import activate_profile_command
    establish_app_persona(name="child", logger_name="child", log_basename="child", presence_dir=tmp)
    resolve_runtime_variables()
    CHILD_ACTION
    print(json.dumps({"job_id": RuntimeVariables.AM_JOB_ID, "starttime": str(RuntimeVariables.AM_STARTTIME),
                      "output": RuntimeVariables.AM_OUTPUT_DIRECTORY}))
    '''
    proc = subprocess.run([sys.executable, "-B", "-c", child], env=child_env, capture_output=True, text=True)
    child_values = None
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    if len(lines) > 0:
        child_values = json.loads(lines[-1])
    print(json.dumps({"rc": proc.returncode, "err": proc.stderr[-400:], "parent": parent, "child": child_values}))
"""


def _parent_then_child(*, child_drops, child_action, tmpdir):
    """
        Activate the command profile in a parent process, then run a child process with the parent's
        environment (minus ``child_drops``) that establishes a persona and runs ``child_action``.
    """
    script = PARENT_THEN_CHILD.replace("CHILD_DROPS", repr(list(child_drops)))
    script = script.replace("CHILD_ACTION", child_action)
    rc, out, err = _run_script(script, env_extra={"TMPDIR": tmpdir}, cwd=tmpdir)
    if rc != 0:
        raise RuntimeError("parent script failed rc=%s: %s" % (rc, err[-800:]))
    rtnval = _last_json_line(out)
    return rtnval


class TestMYT513TracebackPolicyOverride(unittest.TestCase):
    """
        MYT-513: AM_DIAGNOSTICS_TRACEBACK_POLICY_OVERRIDE is applied and validated on activation.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        return

    def tearDown(self):
        self._tmp.cleanup()
        return

    def _activate_with(self, value):
        script = """
            import tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.runtimevariables import resolve_runtime_variables
            from ccai.thisapp.activation import activate_profile_command
            from ccai.errors.xtraceback import TRACEBACK_CONFIG
            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            resolve_runtime_variables()
            activate_profile_command()
            print("POLICY=%s" % TRACEBACK_CONFIG.TRACEBACK_POLICY_OVERRIDE)
        """
        rtnval = _run_script(script, env_extra={"TMPDIR": self._tmp.name,
                                                "AM_DIAGNOSTICS_TRACEBACK_POLICY_OVERRIDE": value},
                             cwd=self._tmp.name)
        return rtnval

    def test_valid_override_is_applied(self):
        rc, out, err = self._activate_with("Full")
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("POLICY=Full", out)
        return

    def test_invalid_override_is_rejected(self):
        rc, out, err = self._activate_with("Bogus")
        self.assertNotEqual(rc, 0, msg="invalid policy accepted: " + out)
        self.assertIn("ConfigurationError", err)
        return


class TestMYT514TestRunOutputTemplate(unittest.TestCase):
    """
        MYT-514: an AM_OUTPUT_DIRECTORY template is expanded once for logs and results, and a literal
        '%' in the output directory is kept.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        return

    def tearDown(self):
        self._tmp.cleanup()
        return

    def _activate_testrun(self, outdir):
        script = """
            import json, os, tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.runtimevariables import resolve_runtime_variables, RuntimeVariables
            from ccai.thisapp.activation import activate_profile_job
            from ccai.thisapp.enumerations import JobType
            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            resolve_runtime_variables()
            activate_profile_job(JobType.TestRun)
            print(json.dumps({"out": RuntimeVariables.AM_OUTPUT_DIRECTORY,
                              "log": RuntimeVariables.AM_LOG_DIRECTORY,
                              "res": RuntimeVariables.AM_RESULT_PATH_FOR_TESTS}))
        """
        rtnval = _run_script(script, env_extra={"TMPDIR": self._tmp.name, "AM_OUTPUT_DIRECTORY": outdir},
                             cwd=self._tmp.name)
        return rtnval

    def test_template_expanded_for_logs_and_results(self):
        rc, out, err = self._activate_testrun(os.path.join(self._tmp.name, "run-%(starttime)s"))
        self.assertEqual(rc, 0, msg=err[-800:])
        values = _last_json_line(out)
        self.assertNotIn("%(starttime)s", values["log"])
        self.assertEqual(values["log"], values["res"])
        self.assertEqual(values["out"], values["res"])
        return

    def test_literal_percent_in_output_directory(self):
        outdir = os.path.join(self._tmp.name, "100%done")
        rc, out, err = self._activate_testrun(outdir)
        self.assertEqual(rc, 0, msg=err[-800:])
        values = _last_json_line(out)
        self.assertEqual(values["res"], outdir)
        return


class TestMYT515StartTimeRoundTrip(unittest.TestCase):
    """
        MYT-515: AM_STARTTIME is exported in a format a child process can parse.
    """

    def test_child_process_resolves_inherited_starttime(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = _parent_then_child(child_drops=["AM_ACTIVATION_PROFILE"], child_action="pass", tmpdir=tmp)
        self.assertEqual(result["rc"], 0, msg=result["err"])
        self.assertEqual(result["child"]["starttime"], result["parent"]["starttime"])
        return


class TestMYT516ActivationProfileInherited(unittest.TestCase):
    """
        MYT-516: AM_ACTIVATION_PROFILE stays in-process; a child process can activate its own profile and
        inherits the parent's start time, job id and output directory.
    """

    def test_child_process_can_activate_a_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            # AM_STARTTIME dropped so this does not depend on the MYT-515 fix.
            result = _parent_then_child(child_drops=["AM_STARTTIME"],
                                        child_action="activate_profile_command()", tmpdir=tmp)
        self.assertEqual(result["rc"], 0, msg=result["err"])
        return

    def test_child_process_inherits_starttime_job_id_and_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = _parent_then_child(child_drops=[], child_action="activate_profile_command()", tmpdir=tmp)
        self.assertEqual(result["rc"], 0, msg=result["err"])
        self.assertEqual(result["child"], result["parent"])
        return


class TestMYT517ExtensionModuleList(unittest.TestCase):
    """
        MYT-517: AM_EXTENSIONS items are split on ',' and stripped.
    """

    def test_whitespace_after_separator_is_ignored(self):
        script = """
            import tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ConfiguredSuperFactorySingleton
            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp,
                                  extensions="json, os.path")
            ConfiguredSuperFactorySingleton()
        """
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = _run_script(script, env_extra={"TMPDIR": tmp}, cwd=tmp)
        self.assertEqual(rc, 0, msg=err[-800:])
        return


class TestMYT822ConsoleProfileLevels(unittest.TestCase):
    """
        MYT-822: the console profile uses AM_LOG_LEVEL_FILE for the log file and honours
        AM_INTERACTIVE_CONSOLE='True' from the environment.
    """

    def _activate_console(self):
        script = """
            import logging, tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.runtimevariables import resolve_runtime_variables
            from ccai.thisapp.activation import activate_profile_console
            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            resolve_runtime_variables()
            activate_profile_console()
            print("ROOTLEVEL=%d" % logging.getLogger().level)
        """
        with tempfile.TemporaryDirectory() as tmp:
            rtnval = _run_script(script, env_extra={"TMPDIR": tmp, "AM_LOG_LEVEL_FILE": "DEBUG",
                                                    "AM_INTERACTIVE_CONSOLE": "True"}, cwd=tmp)
        return rtnval

    def test_file_level_comes_from_am_log_level_file(self):
        rc, out, err = self._activate_console()
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("ROOTLEVEL=10", out)
        return

    def test_interactive_console_string_true_shows_output_folder(self):
        rc, out, err = self._activate_console()
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("OUTPUT FOLDER:", out)
        return


class TestMYT823AccessorCacheReset(unittest.TestCase):
    """
        MYT-823: reset_app_persona() clears the application instance cached by the accessors.
    """

    def setUp(self):
        from ccai.thisapp.persona import reset_app_persona
        reset_app_persona()
        self._tmp = tempfile.TemporaryDirectory()
        return

    def tearDown(self):
        from ccai.thisapp.persona import reset_app_persona
        reset_app_persona()
        self._tmp.cleanup()
        return

    def test_variables_follow_the_new_persona(self):
        from ccai.thisapp.persona import establish_app_persona, reset_app_persona
        from ccai.thisapp.personavariables import PersonaVariables
        establish_app_persona(name="one", logger_name="one", log_basename="one",
                              presence_dir=os.path.join(self._tmp.name, "one"))
        self.assertEqual(PersonaVariables.AM_NAME, "one")
        reset_app_persona()
        establish_app_persona(name="two", logger_name="two", log_basename="two",
                              presence_dir=os.path.join(self._tmp.name, "two"))
        self.assertEqual(PersonaVariables.AM_NAME, "two")
        return


class TestMYT824ContextRemoveAndPaths(unittest.TestCase):
    """
        MYT-824: remove(ignore_missing=True) holds below the first level; invalid path characters are
        rejected instead of being dropped.
    """

    def test_ignore_missing_on_nested_path(self):
        ctx = Context()
        ctx.insert("/a/b/q", 1)
        ctx.remove("/a/b/zz", ignore_missing=True)
        self.assertEqual(ctx.lookup("/a/b/q"), 1)
        return

    def test_ignore_missing_on_missing_middle_segment(self):
        ctx = Context()
        ctx.insert("/a/b/q", 1)
        ctx.remove("/a/zz/c", ignore_missing=True)
        self.assertEqual(ctx.lookup("/a/b/q"), 1)
        return

    def test_cursor_ignore_missing_on_nested_path(self):
        ctx = Context()
        ctx.insert("/a/b/q", 1)
        cursor = ctx.lookup("/a", raise_error=True)
        cursor.remove("/b/zz", raise_error=True, ignore_missing=True)
        self.assertEqual(ctx.lookup("/a/b/q"), 1)
        return

    def test_missing_nested_path_still_raises_without_ignore_missing(self):
        ctx = Context()
        ctx.insert("/a/b/q", 1)
        with self.assertRaises(LookupError):
            ctx.remove("/a/zz/c")
        return

    def test_invalid_path_character_is_rejected(self):
        ctx = Context()
        with self.assertRaises(ValueError):
            ctx.insert("/a/my key/x", 1)
        return


class TestMYT825EllipsisSentinel(unittest.TestCase):
    """
        MYT-825: unset optional variables read back as None, and AM_SETTINGS_FILENAME is set by the persona.
    """

    def setUp(self):
        from ccai.thisapp.persona import reset_app_persona
        reset_app_persona()
        self._tmp = tempfile.TemporaryDirectory()
        return

    def tearDown(self):
        from ccai.thisapp.persona import reset_app_persona
        reset_app_persona()
        self._tmp.cleanup()
        return

    def test_settings_filename_is_not_ellipsis(self):
        from ccai.thisapp.persona import establish_app_persona
        from ccai.thisapp.personavariables import PersonaVariables
        establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=self._tmp.name)
        self.assertEqual(PersonaVariables.AM_SETTINGS_FILENAME, os.path.join(self._tmp.name, "settings.config"))
        return

    def test_unset_optional_variable_is_none(self):
        from ccai.thisapp.persona import establish_app_persona
        from ccai.thisapp.appvardesc import AppVarDesc, VariableSource
        from ccai.thisapp.appvarset import AppVarSet
        from ccai.thisapp.wellknown import ThisApplicationSingleton

        class Desc(AppVarSet):
            AM_TEST_UNSET_OPTIONAL = AppVarDesc(source=VariableSource.NONE)

        establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=self._tmp.name)
        self.assertIsNone(ThisApplicationSingleton().get_variable_value(Desc.AM_TEST_UNSET_OPTIONAL))
        return


class TestMYT037DescriptorConverter(unittest.TestCase):
    """
        MYT-037: the converter declared on an AppVarDesc is applied to string values, and list overrides
        are exported to child processes comma-joined (D15).
    """

    def test_descriptor_converter_applied_to_string_value(self):
        script = """
            import tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.appvardesc import AppVarDesc
            from ccai.thisapp.appvarset import AppVarSet
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ThisApplicationSingleton

            class Desc(AppVarSet):
                AM_TEST_NAMES = AppVarDesc(default=None, converter=lambda s: s.split(";"))

            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            print("VALUE=%r" % (ThisApplicationSingleton().get_variable_value(Desc.AM_TEST_NAMES),))
        """
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = _run_script(script, env_extra={"TMPDIR": tmp, "AM_TEST_NAMES": "a;b"}, cwd=tmp)
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("VALUE=['a', 'b']", out)
        return

    def test_descriptor_converter_not_applied_to_override_value(self):
        script = """
            import tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.appvardesc import AppVarDesc
            from ccai.thisapp.appvarset import AppVarSet
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ThisApplicationSingleton

            class Desc(AppVarSet):
                AM_TEST_NAMES = AppVarDesc(default=None, converter=lambda s: s.split(","))

            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            this_app = ThisApplicationSingleton()
            this_app.override_variable_value(Desc.AM_TEST_NAMES, ["a", "b"])
            print("VALUE=%r" % (this_app.get_variable_value(Desc.AM_TEST_NAMES),))
        """
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = _run_script(script, env_extra={"TMPDIR": tmp}, cwd=tmp)
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("VALUE=['a', 'b']", out)
        return

    def test_list_override_is_exported_comma_joined_and_read_back_by_child(self):
        script = """
            import json, os, subprocess, sys, tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.appvardesc import AppVarDesc
            from ccai.thisapp.appvarset import AppVarSet
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ThisApplicationSingleton

            class Desc(AppVarSet):
                AM_TEST_SOURCES = AppVarDesc(default=None,
                                             converter=lambda s: [i.strip() for i in s.split(",") if i.strip()])

            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            this_app = ThisApplicationSingleton()
            this_app.override_variable_value(Desc.AM_TEST_SOURCES, ["default-credentials", "lab-credentials"])
            single_app_value = os.environ["AM_TEST_SOURCES"]

            child = '''
            import json, tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.appvardesc import AppVarDesc
            from ccai.thisapp.appvarset import AppVarSet
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ThisApplicationSingleton

            class Desc(AppVarSet):
                AM_TEST_SOURCES = AppVarDesc(default=None,
                                             converter=lambda s: [i.strip() for i in s.split(",") if i.strip()])

            establish_app_persona(name="c", logger_name="c", log_basename="c", presence_dir=tmp)
            print(json.dumps(ThisApplicationSingleton().get_variable_value(Desc.AM_TEST_SOURCES)))
            '''
            proc = subprocess.run([sys.executable, "-B", "-c", child], env=dict(os.environ),
                                  capture_output=True, text=True)
            child_value = json.loads(proc.stdout.splitlines()[-1]) if proc.returncode == 0 else proc.stderr[-400:]
            print(json.dumps({"env": single_app_value, "child": child_value}))
        """
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = _run_script(script, env_extra={"TMPDIR": tmp}, cwd=tmp)
        self.assertEqual(rc, 0, msg=err[-800:])
        values = _last_json_line(out)
        self.assertEqual(values["env"], "default-credentials,lab-credentials")
        self.assertEqual(values["child"], ["default-credentials", "lab-credentials"])
        return

    def test_single_item_list_override_is_not_exported_as_python_repr(self):
        script = """
            import os, tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.appvardesc import AppVarDesc
            from ccai.thisapp.appvarset import AppVarSet
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ThisApplicationSingleton

            class Desc(AppVarSet):
                AM_TEST_SOURCES = AppVarDesc(default=None)

            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            ThisApplicationSingleton().override_variable_value(Desc.AM_TEST_SOURCES, ["default-credentials"])
            print("ENV=%s" % os.environ["AM_TEST_SOURCES"])
        """
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = _run_script(script, env_extra={"TMPDIR": tmp}, cwd=tmp)
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("ENV=default-credentials\n", out)
        return


class TestNonInheritableOverrideNotExported(unittest.TestCase):
    """
        Guard for MYT-208 (codecraftai-configuration): an AppVarDesc declared with overrides=False keeps
        its override in-process and out of os.environ.
    """

    def test_non_inheritable_override_is_not_exported(self):
        script = """
            import os, tempfile
            tmp = tempfile.mkdtemp()
            from ccai.thisapp.appvardesc import AppVarDesc
            from ccai.thisapp.appvarset import AppVarSet
            from ccai.thisapp.persona import establish_app_persona
            from ccai.thisapp.wellknown import ThisApplicationSingleton

            class Desc(AppVarSet):
                AM_TEST_SECRET = AppVarDesc(default=None, overrides=False)

            establish_app_persona(name="p", logger_name="p", log_basename="p", presence_dir=tmp)
            ThisApplicationSingleton().override_variable_value(Desc.AM_TEST_SECRET, "s3cret")
            print("ENV=%r" % os.environ.get("AM_TEST_SECRET"))
            print("VAL=%r" % ThisApplicationSingleton().get_variable_value(Desc.AM_TEST_SECRET))
        """
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = _run_script(script, env_extra={"TMPDIR": tmp}, cwd=tmp)
        self.assertEqual(rc, 0, msg=err[-800:])
        self.assertIn("ENV=None", out)
        self.assertIn("VAL='s3cret'", out)
        return


if __name__ == "__main__":
    unittest.main()
