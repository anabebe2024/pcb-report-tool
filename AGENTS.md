# Project UI/UX Rules

- Follow `docs/UI_DESIGN_SYSTEM.md` and use `ui_design_system.py` for every new UI.
- Preserve the Windows offline executable, business schema, measurement rules and managed file library.
- Use semantic light/dark theme tokens; never add independent hard-coded UI palettes.
- Reuse component factories and keep keyboard focus, disabled and error states accessible.
- Keep data tables, charts and inputs opaque. Do not imitate Apple-native glass with live blur or window alpha.
- Merge visual settings when saving; preserve unknown settings, user colors and locked values.
- Keep selection as an outline and locked cells pale orange with readable foregrounds.
- Verify both themes, reduced motion, increased contrast, keyboard navigation and scaling before delivery.
- Capture real running UI for documentation; distinguish simulated scaling from physical-device verification.
- These project UI rules supplement, and do not replace, the user's filesystem and execution instructions.

<!-- LHZ-project-coding-initial:begin -->
## Development Workflow

- Stack: Python 3.12, Tkinter/Canvas, SQLite; offline Pillow/OpenCV/NumPy/Tesseract. Reuse installed runtimes, do not install dependencies without approval.
- `pcb_report_app.py` composes the UI mixins; `ui_design_system.py` owns styling. `library_store.py` owns SQLite and managed files. Excel extraction, image metrology, statistics and exports remain separate modules.
- Root `test_*.py` are unittest regressions. `build_*.py`, `validate_*.py`, `verify_*.py` include release-specific scripts; inspect their side effects before running them. Versioned releases, original reports and user data are not disposable source files.
- Workflow: read requirements and affected callers → Ponytail smallest complete implementation → establish relevant check baseline → code-simplifier assessment → tests/static checks → applicable Ponytail review → delivery. Preserve calibration, validation, locks, migration and source traceability.
- Read Ponytail, stop-that-shit and code-simplifier from the current session's discovered Skill paths when applicable; never hard-code plugin cache versions. Apply minimal-change principles and the Stop Ladder. Choose review/change per user request, not as permanent authorization. Missing Skills require an explicit degraded-workflow report, not an installation or a claimed invocation.
- Simplification policy: Standard (project workflow policy, not a Skill command parameter). After each independent feature/refactor, assess only this task's diff once for reuse, quality and efficiency. Preserve interfaces, output, exceptions, logging, validation and side effects; skip edits without a concrete benefit. Keep a recoverable pre-simplification diff and distinguish existing user changes. Revert only your own simplification if checks regress, then verify again; never reset the whole working tree.
- Reuse baseline evidence while code is unchanged. Read the available ponytail-review Skill for final in-scope review; otherwise report ordinary review as a fallback. New sessions must rediscover Skills. Do not register a command Hook to pretend it executes model-based simplification.
- Guard is currently watch-only/unconfirmed. A first-line user directive such as `$stop-that-shit change -- <task>` is required to arm that mode; these project instructions do not activate it. Do not claim unverified Hook registration, triggering or action blocking.
- Commands run from the project root with process-local `TEMP`/`TMP=E:\AI_TempFile` and `-B`. Targeted check: `& 'D:\AI_Application\venvs\thermal_report_manager\Scripts\python.exe' -B -m unittest test_layer_sequence test_slice_images -v`. Full gate: the same interpreter with `-B -m unittest discover -v`. Nonzero exit is failure; report tests not run.
- Build only when release delivery is requested: the existing `build_library_release.py` requires an explicit version and isolated validation store. Never run a release validator against the user's working store or overwrite a frozen release while refactoring.
- Local Git repository initialized on main; private datasets and release artifacts are excluded by .gitignore. No CI, formatter, linter or type-check entrypoint was confirmed. Do not invent successful checks or configure global Hooks/trust. Root rules cover this tree; recheck for child AGENTS/override files before editing there.
- These are model instructions, not a guarantee that plugins execute for every reasoning step or persist across sessions. Use task-relevant Skills only and retain existing UI/UX and filesystem rules.
<!-- LHZ-project-coding-initial:end -->
