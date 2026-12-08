"""Verify path-driven RQ1 evidence from JavaScript and TypeScript tests."""

import unittest

from COMMON.rq1_web import collect_web_assertions


class WebAssertionTest(unittest.TestCase):
    def match(self, sources, production, definitions=None):
        return collect_web_assertions(sources, production, definitions)

    def test_tracks_result_to_local_named_export_and_ignores_unused_import(self):
        test = "packages/client/src/checked.test.ts"
        module = "packages/client/src/logic.ts"
        source = """
            import { operate as run } from './logic';
            import { unrelated } from './other';
            import { test, expect } from 'vitest';
            test('direct', () => { expect(run()).toBe(2); });
            test('local', async () => { const actual = await run(); expect(actual).toEqual(2); });
        """
        rows = self.match({test: source}, {
            module: "export function operate() { return 2; }",
            "packages/client/src/other.ts": "export function unrelated() {}",
        })[test]
        self.assertEqual(set(rows), {"direct", "local"})
        for records in rows.values():
            self.assertEqual([(row["module"], row["symbol"]) for row in records], [(module, "operate")])
            self.assertGreater(records[0]["line"], 0)

    def test_checks_named_default_and_namespace_exports_in_js(self):
        test = "test/api.test.js"
        source = """
            import Action from '../src/actions';
            import * as util from '../src/actions';
            test('one', () => { const obj = new Action(); expect(obj.compute()).toBe(1); });
            test('two', () => { expect(util.check()).toBeTruthy(); });
        """
        module = "src/actions/index.js"
        rows = self.match({test: source}, {
            module: "export default class Action { compute() { return 1; } }"
                    "const check = () => true; export { check };"
        })[test]
        self.assertEqual({r["module"] for group in rows.values() for r in group}, {module})
        self.assertEqual(rows["two"][0]["symbol"], "check")

    def test_expected_value_providers_are_audited_separately_from_observed_modules(self):
        test = "tests/api.spec.ts"
        source = """
            import { a } from '../src/one';
            import { b, EMPTY } from '../src/two';
            it('both', () => { expect(a()).toEqual(b()); });
            it('constant', () => { expect(a()).toBe(EMPTY); });
            it('different calls', () => { expect(a()).toBe(1); expect(b()).toBe(2); });
        """
        production = {"src/one.ts": "export const a = () => 1;",
                      "src/two.ts": "export const b = () => 2; export const EMPTY = '';"}
        rows = self.match({test: source}, production)[test]
        for name, symbol in (("both", "b"), ("constant", "EMPTY")):
            self.assertEqual([row["module"] for row in rows[name]], ["src/one.ts"])
            self.assertEqual(rows[name][0]["expected_symbols"], [{"path": "src/two.ts", "symbol": symbol}])
        self.assertEqual({r["module"] for r in rows["different calls"]}, set(production))

    def test_reexports_types_external_and_ambiguous_paths_are_unverified(self):
        test = "test/alias.test.ts"
        source = """
            import { remote } from '../src/facade';
            import type { OnlyType } from '../src/types';
            import { external } from 'pkg';
            import { ambiguous } from '../src/multi';
            test('façade', () => { expect(remote()).toBe(1); });
            test('type', () => { expect(OnlyType).toBeDefined(); });
            test('external', () => { expect(external()).toBe(1); });
            test('ambiguous', () => { expect(ambiguous()).toBe(1); });
        """
        rows = self.match({test: source}, {
            "src/facade.ts": "export { remote } from './impl';",
            "src/impl.ts": "export function remote() { return 1; }",
            "src/types.ts": "export interface OnlyType { x: number; }",
            "src/multi.ts": "export const ambiguous = () => 1;",
            "src/multi.js": "export const ambiguous = () => 1;",
        })[test]
        self.assertEqual({r["module"] for group in rows.values() for r in group}, {""})
        self.assertEqual(rows["façade"][0]["candidate_module"], "src/facade.ts")

    def test_resolves_direct_component_from_rendered_result(self):
        test = "ui/Alert.test.tsx"
        module = "ui/index.tsx"
        source = """
            import { render } from '@testing-library/react';
            import { Alert } from '.';
            test('renders a warning', () => {
                const {container} = render(<Alert />);
                expect(container).toHaveTextContent('Default message');
            });
        """
        rows = self.match({test: source}, {
            module: "export const Alert = () => <div>Default message</div>;"
        })[test]
        self.assertEqual(rows["renders a warning"][0]["module"], module)

    def test_local_render_helper_does_not_replace_the_component_under_test(self):
        test = "ui/Alert.test.tsx"
        module = "ui/Alert.tsx"
        source = """
            import { render } from './testing';
            import { Alert } from './Alert';
            test('warning', () => {
                const {container} = render(<Alert />);
                expect(container).toHaveTextContent('Default');
            });
        """
        rows = self.match({test: source}, {
            module: "export const Alert = () => <div>Default</div>;",
            "ui/testing.tsx": "export const render = (component) => renderLibrary(component);"
        })[test]["warning"]
        self.assertEqual({r["module"] for r in rows}, {"", module})

    def test_screen_queries_follow_the_checked_output_of_a_single_mounted_export(self):
        test = "ui/Alert.test.tsx"
        module = "ui/Alert.tsx"
        source = """
            import { render as mount, screen as view, fireEvent } from '@testing-library/react';
            import { Alert as Notice } from './Alert';
            import { Shell } from '../test-utils';
            const clickWarning = () => fireEvent.click(view.getByTestId('warning'));
            test('notice', () => {
                mount(<Notice />, { wrapper: Shell });
                expect(view.queryByTestId('warning')).toBeInTheDocument();
                clickWarning();
                expect(view.getByRole('tooltip')).toHaveTextContent('expanded.details');
                expect(view.getByText('wrapper-only')).toBeVisible();
            });
        """
        production = {module: """export const Alert = () => <strong data-testid="warning">expanded.details</strong>;
                                  export const Unrelated = () => <div>wrapper-only</div>;"""}
        rows = self.match({test: source}, production)[test]["notice"]
        self.assertEqual([(r["module"], r.get("evidence_kind")) for r in rows],
                         [(module, "rendered_screen"), (module, "rendered_screen"), ("", None)])

    def test_stale_mocked_conditional_or_shadowed_screen_does_not_verify_a_module(self):
        test = "ui/Alert.test.tsx"
        production = {"ui/Alert.tsx": "export const Alert = () => <div data-testid='warning' />;"}
        imports = """import { render, screen, cleanup } from '@testing-library/react';
                     import { vi } from 'vitest';
                     import { Alert } from './Alert';"""
        check = "expect(screen.getByTestId('warning')).toBeInTheDocument();"
        mount = "render(<Alert />);"
        scenarios = [
            ("", mount + "cleanup();" + check),
            ("", mount + "unknownHelper();" + check),
            ("", "if (active) { " + mount + " }" + check),
            ("", mount + mount + check),
            ("", check + mount),
            ("", mount + "const screen = fake;" + check),
            ("", "render(<Alert />, {container: other});" + check),
            ("", "render(<Alert content={<Other />} />);" + check),
            ("beforeEach(() => render(<Other />));", mount + check),
            ("vi.mock('./Alert');", mount + check),
            ("const { doMock: install } = vi; install('./Alert');", mount + check),
            ("const j = vi; let install; install = j['mock']; install('./Alert');", mount + check),
            ("let install; ({ spyOn: install } = jest); install(screen, 'getByTestId');", mount + check),
        ]
        for setup, body in scenarios:
            with self.subTest(setup=setup, body=body):
                source = f"{imports} {setup} test('notice', () => {{ {body} }});"
                rows = self.match({test: source}, production)[test]["notice"]
                self.assertFalse(any(row["module"] for row in rows))

    def test_mock_shadowing_and_unknown_assertions_remain_unresolved(self):
        module = "logic.js"
        production = {module: "export const value = () => 1;"}
        mocked, shadowed = "mock.test.js", "shadow.test.js"
        rows = self.match({
            mocked: """import { value } from './logic'; import {vi as v} from 'vitest';
                        v.mock('./logic'); test('mocked', () => { expect(value()).toBe(1); });""",
            shadowed: """import { value } from './logic';
                         test('shadowed', (value) => { expect(value()).toBe(1); });
                         test('missing', () => { const unknown = 1; expect(unknown).toBe(1); });"""
        }, production)
        self.assertEqual({r["module"] for tests in rows.values() for group in tests.values() for r in group}, {""})

    def test_explicit_test_names_and_missing_definition(self):
        path = "tests/direct.spec.ts"
        source = "import {value} from '../value'; test('one', () => expect(value()).toBe(1));"
        rows = self.match({path: source}, {"value.ts": "export const value = () => 1;"},
                          {path: ["one", "not recognized"]})[path]
        self.assertEqual(rows["one"][0]["module"], "value.ts")
        self.assertEqual(rows["not recognized"], [])

    def test_local_export_alias_rebindings_are_review_only(self):
        test = "source.test.ts"
        source = """
            import { f, g } from './source';
            test('f', () => expect(f()).toBe(1));
            test('g', () => expect(g()).toBe(1));
        """
        production = {"source.ts": """
            import { original } from './other';
            export { original as f };
            let g = () => 1;
            g = original;
            export { g };
        """}
        rows = self.match({test: source}, production)[test]
        self.assertTrue(all(r["module"] == "" for group in rows.values() for r in group))


if __name__ == "__main__":
    unittest.main()
