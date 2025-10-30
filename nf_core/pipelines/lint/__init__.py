"""Linting policy for nf-core pipeline projects.

Tests Nextflow-based pipelines to check that they adhere to
the nf-core community guidelines.
"""

import datetime
import json
import logging
import os
from pathlib import Path
from typing import List, Optional, Tuple, Union

import git
import rich
import rich.progress
from git.exc import InvalidGitRepositoryError
from rich.console import group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

import nf_core.modules.lint
import nf_core.pipelines.lint_utils
import nf_core.subworkflows.lint
import nf_core.utils
from nf_core import __version__
from nf_core.components.lint import ComponentLint
from nf_core.pipelines.lint_utils import console
from nf_core.utils import plural_s as _s
from nf_core.utils import strip_ansi_codes

from .actions_awsfulltest import actions_awsfulltest
from .actions_awstest import actions_awstest
from .actions_ci import actions_ci
from .actions_schema_validation import actions_schema_validation
from .configs import base_config, modules_config
from .files_exist import files_exist
from .files_unchanged import files_unchanged
from .included_configs import included_configs
from .merge_markers import merge_markers
from .modules_json import modules_json
from .modules_structure import modules_structure
from .multiqc_config import multiqc_config
from .nextflow_config import nextflow_config
from .nfcore_yml import nfcore_yml
from .pipeline_name_conventions import pipeline_name_conventions
from .pipeline_todos import pipeline_todos
from .plugin_includes import plugin_includes
from .readme import readme
from .schema_description import schema_description
from .schema_lint import schema_lint
from .schema_params import schema_params
from .system_exit import system_exit
from .template_strings import template_strings
from .version_consistency import version_consistency

log = logging.getLogger(__name__)


def __init__(self, wf_path, release_mode=False, fix=(), key=None,
        fail_ignored=False, fail_warned=False, hide_progress=False):
        """Initialise linting object"""
        super().__init__(wf_path)
        self.release_mode = release_mode
        self.fix = fix
        self.key = key
        self.fail_ignored = fail_ignored
        self.fail_warned = fail_warned
        self.hide_progress = hide_progress
        
        self.passed = []
        self.failed = []
        self.warned = []
        self.ignored = []
        
        self.lint_config = {}
        
        # Load pipeline information
        self._load()

    @staticmethod
    def _get_all_lint_tests(release_mode):
        """Get all available lint tests"""
        tests = [
            "actions_awsfulltest",
            "actions_awstest",
            "actions_ci",
            "actions_schema_validation",
            "base_config",
            "files_exist",
            "files_unchanged",
            "included_configs",
            "merge_markers",
            "modules_config",
            "modules_json",
            "modules_structure",
            "multiqc_config",
            "nextflow_config",
            "nfcore_yml",
            "pipeline_name_conventions",
            "pipeline_todos",
            "plugin_includes",
            "readme",
            "schema_description",
            "schema_lint",
            "schema_params",
            "system_exit",
            "template_strings",
            "version_consistency",
        ]
        
        if release_mode:
            tests.extend([
                "files_unchanged",
            ])
        
        return tests

    def _load(self) -> bool:
        """Load information about the pipeline into the PipelineLint object"""
        try:
            self.load_pipeline_config()
            return True
        except Exception as e:
            log.error(f"Failed to load pipeline: {e}")
            return False

    def _load_lint_config(self) -> bool:
        """Parse a pipeline lint config file.

        Load the '.nf-core.yml'  config file and extract
        the lint config from it

        Add parsed config to the `self.lint_config` class attribute.
        """
        config_fn = Path(self.wf_path) / ".nf-core.yml"
        
        if config_fn.exists():
            try:
                import yaml
                with open(config_fn) as f:
                    full_config = yaml.safe_load(f)
                    self.lint_config = full_config.get("lint", {})
            except Exception as e:
                log.warning(f"Failed to parse .nf-core.yml: {e}")
                self.lint_config = {}
        else:
            self.lint_config = {}
        
        return True

    def _lint_pipeline(self) -> None:
        """Main linting function.

        Takes the pipeline directory as the primary input and iterates through
        the different linting checks in order. Collects any warnings or errors
        into object attributes: ``passed``, ``ignored``, ``warned`` and ``failed``.
        """
        # Determine which tests to run
        if self.key:
            tests_to_run = self.key
        else:
            tests_to_run = self._get_all_lint_tests(self.release_mode)
        
        # Create progress bar
        progress_bar = rich.progress.Progress(
            disable=self.hide_progress,
            console=console,
        )
        
        with progress_bar:
            task = progress_bar.add_task("Running lint checks...", total=len(tests_to_run))
            
            for test in tests_to_run:
                # Get the test function
                test_func = getattr(self, test, None)
                if test_func is None:
                    continue
                
                # Run the test
                try:
                    test_func()
                except Exception as e:
                    log.error(f"Error running test {test}: {e}")
                
                progress_bar.update(task, advance=1)

    def _print_results(self, show_passed):
        """Print linting results to the command line.

        Uses the ``rich`` library to print a set of formatted tables to the command line
        summarising the linting results.
        """
        # Create tables for each result type
        if self.passed and show_passed:
            table = Table(title="[green]Passed", show_header=True, header_style="bold green")
            table.add_column("Test Name")
            table.add_column("Message")
            for test_name, message in self.passed:
                table.add_row(test_name, message or "")
            console.print(table)
        
        if self.warned:
            table = Table(title="[yellow]Warnings", show_header=True, header_style="bold yellow")
            table.add_column("Test Name")
            table.add_column("Message")
            for test_name, message in self.warned:
                table.add_row(test_name, message or "")
            console.print(table)
        
        if self.failed:
            table = Table(title="[red]Failed", show_header=True, header_style="bold red")
            table.add_column("Test Name")
            table.add_column("Message")
            for test_name, message in self.failed:
                table.add_row(test_name, message or "")
            console.print(table)
        
        if self.ignored:
            table = Table(title="[blue]Ignored", show_header=True, header_style="bold blue")
            table.add_column("Test Name")
            table.add_column("Message")
            for test_name, message in self.ignored:
                table.add_row(test_name, message or "")
            console.print(table)

    def _print_summary(self):
        """Print summary of linting results"""
        total_passed = len(self.passed)
        total_failed = len(self.failed)
        total_warned = len(self.warned)
        total_ignored = len(self.ignored)
        total_tests = total_passed + total_failed + total_warned + total_ignored
        
        summary = f"\n[bold]Linting Results Summary[/bold]\n"
        summary += f"  Total: {total_tests}\n"
        summary += f"  [green]Passed: {total_passed}[/green]\n"
        summary += f"  [red]Failed: {total_failed}[/red]\n"
        summary += f"  [yellow]Warned: {total_warned}[/yellow]\n"
        summary += f"  [blue]Ignored: {total_ignored}[/blue]\n"
        
        console.print(Markdown(summary))

    def _get_results_md(self):
        """
        Create a markdown file suitable for posting in a GitHub comment.

        Returns:
            markdown (str): Formatting markdown content
        """
        md = f"# nf-core Lint Results\n\n"
        md += f"**Pipeline:** {self.name}\n"
        md += f"**Linting Date:** {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        md += f"**nf-core version:** {__version__}\n\n"
        
        if self.passed:
            md += "## Passed\n\n"
            for test_name, message in self.passed:
                md += f"- **{test_name}**: {message or 'Passed'}\n"
            md += "\n"
        
        if self.warned:
            md += "## Warnings\n\n"
            for test_name, message in self.warned:
                md += f"- **{test_name}**: {message or 'Warning'}\n"
            md += "\n"
        
        if self.failed:
            md += "## Failed\n\n"
            for test_name, message in self.failed:
                md += f"- **{test_name}**: {message or 'Failed'}\n"
            md += "\n"
        
        if self.ignored:
            md += "## Ignored\n\n"
            for test_name, message in self.ignored:
                md += f"- **{test_name}**: {message or 'Ignored'}\n"
            md += "\n"
        
        return md

    def _save_json_results(self, json_fn):
        """
        Function to dump lint results to a JSON file for downstream use

        Arguments:
            json_fn (str): File path to write JSON to.
        """
        results = {
            "passed": self.passed,
            "failed": self.failed,
            "warned": self.warned,
            "ignored": self.ignored,
            "pipeline": self.name,
            "timestamp": datetime.datetime.now().isoformat(),
            "nf_core_version": __version__,
            "release_mode": self.release_mode,
        }
        
        with open(json_fn, "w") as f:
            json.dump(results, f, indent=2)
        
        log.info(f"JSON results written to {json_fn}")

    def _wrap_quotes(self, files: Union[List[str], List[Path], Path]) -> str:
        """Helper function to take a list of filenames and format with markdown.

        Args:
            files (list): List of filenames, eg::

                ['foo', 'bar', 'baz']

        Returns:
            markdown (str): Formatted string of paths separated by word ``or``, eg::

                `foo` or bar` or `baz`
        """
        if isinstance(files, (str, Path)):
            files = [files]
        
        file_list = [f"`{str(f)}`" for f in files]
        
        if len(file_list) == 1:
            return file_list[0]
        elif len(file_list) == 2:
            return f"{file_list[0]} or {file_list[1]}"
        else:
            return " or ".join(file_list)


def run_linting(
    pipeline_dir,
    release_mode: bool = False,
    fix=(),
    key=(),
    show_passed: bool = False,
    fail_ignored: bool = False,
    fail_warned: bool = False,
    sort_by: str = "test",
    md_fn=None,
    json_fn=None,
    hide_progress: bool = False,
) -> Tuple[PipelineLint, Optional[ComponentLint], Optional[ComponentLint]]:
    """Runs all nf-core linting checks on a given Nextflow pipeline project
    in either `release` mode or `normal` mode (default). Returns an object
    of type :class:`PipelineLint` after finished.

    Args:
        pipeline_dir (str): The path to the Nextflow pipeline root directory
        release_mode (bool): Set this to `True`, if the linting should be run in the `release` mode.
                             See :class:`PipelineLint` for more information.

    Returns:
        An object of type :class:`PipelineLint` that contains all the linting results.
        An object of type :class:`ComponentLint` that contains all the linting results for the modules.
        An object of type :class:`ComponentLint` that contains all the linting results for the subworkflows.
    """

    # Verify that the requested tests exist
    if key:
        all_tests = set(PipelineLint._get_all_lint_tests(release_mode)).union(
            set(nf_core.modules.lint.ModuleLint.get_all_module_lint_tests(is_pipeline=True))
        )
        bad_keys = [k for k in key if k not in all_tests]
        if len(bad_keys) > 0:
            raise AssertionError(
                "Test name{} not recognised: '{}'".format(
                    _s(bad_keys),
                    "', '".join(bad_keys),
                )
            )
        log.info("Only running tests: '{}'".format("', '".join(key)))

    # Check if we were given any keys, and if they match any pipeline tests
    if key:
        pipeline_keys = list(set(key).intersection(set(PipelineLint._get_all_lint_tests(release_mode))))
    else:
        # If no key is supplied, run all tests
        pipeline_keys = None

    # Create the lint object
    lint_obj = PipelineLint(pipeline_dir, release_mode, fix, pipeline_keys, fail_ignored, fail_warned, hide_progress)

    # Load the various pipeline configs
    lint_obj._load_lint_config()
    lint_obj.load_pipeline_config()

    if "nfcore_components" in lint_obj.lint_config and not lint_obj.lint_config["nfcore_components"]:
        module_lint_obj = None
        subworkflow_lint_obj = None
    else:
        # Create the modules lint object
        module_lint_obj = nf_core.modules.lint.ModuleLint(pipeline_dir, hide_progress=hide_progress)
        # Create the subworkflows lint object
        try:
            subworkflow_lint_obj = nf_core.subworkflows.lint.SubworkflowLint(pipeline_dir, hide_progress=hide_progress)
        except LookupError:
            subworkflow_lint_obj = None

        # Verify that the pipeline is correctly configured and has  a modules.json file
        module_lint_obj.has_valid_directory()
        module_lint_obj.has_modules_file()
        # Run only the tests we want
        if key:
            # Select only the module lint tests
            module_lint_tests = list(
                set(key).intersection(set(nf_core.modules.lint.ModuleLint.get_all_module_lint_tests(is_pipeline=True)))
            )
            # Select only the subworkflow lint tests
            subworkflow_lint_tests = list(
                set(key).intersection(
                    set(nf_core.subworkflows.lint.SubworkflowLint.get_all_subworkflow_lint_tests(is_pipeline=True))
                )
            )
        else:
            # If no key is supplied, run the default modules tests
            module_lint_tests = list(("module_changes", "module_version"))
            subworkflow_lint_tests = list(("subworkflow_changes", "subworkflow_version"))
        module_lint_obj.filter_tests_by_key(module_lint_tests)
        if subworkflow_lint_obj is not None:
            subworkflow_lint_obj.filter_tests_by_key(subworkflow_lint_tests)

        # Set up files for component linting test
        module_lint_obj.set_up_pipeline_files()
        if subworkflow_lint_obj is not None:
            subworkflow_lint_obj.set_up_pipeline_files()

    # Run the pipeline linting tests
    try:
        lint_obj._lint_pipeline()
    except AssertionError as e:
        log.critical(f"Critical error: {e}")
        log.info("Stopping tests...")
        return lint_obj, module_lint_obj, subworkflow_lint_obj

    if module_lint_obj is not None:
        # Run the module lint tests
        if len(module_lint_obj.all_local_components) > 0:
            module_lint_obj.lint_modules(module_lint_obj.all_local_components, local=True)
        if len(module_lint_obj.all_remote_components) > 0:
            module_lint_obj.lint_modules(module_lint_obj.all_remote_components, local=False)
    if subworkflow_lint_obj is not None:
        # Run the subworkflows lint tests
        if len(subworkflow_lint_obj.all_local_components) > 0:
            subworkflow_lint_obj.lint_subworkflows(subworkflow_lint_obj.all_local_components, local=True)
        if len(subworkflow_lint_obj.all_remote_components) > 0:
            subworkflow_lint_obj.lint_subworkflows(subworkflow_lint_obj.all_remote_components, local=False)

    # Print the results
    lint_obj._print_results(show_passed)
    if module_lint_obj is not None:
        module_lint_obj._print_results(show_passed, sort_by=sort_by)
    if subworkflow_lint_obj is not None:
        subworkflow_lint_obj._print_results(show_passed, sort_by=sort_by)
    nf_core.pipelines.lint_utils.print_joint_summary(lint_obj, module_lint_obj, subworkflow_lint_obj)
    nf_core.pipelines.lint_utils.print_fixes(lint_obj)

    # Save results to Markdown file
    if md_fn is not None:
        log.info(f"Writing lint results to {md_fn}")
        markdown = lint_obj._get_results_md()
        with open(md_fn, "w") as fh:
            fh.write(markdown)

    # Save results to JSON file
    if json_fn is not None:
        lint_obj._save_json_results(json_fn)

    # Reminder about --release mode flag if we had failures
    if len(lint_obj.failed) > 0:
        if release_mode:
            log.info("Reminder: Lint tests were run in --release mode.")

    return lint_obj, module_lint_obj, subworkflow_lint_obj
