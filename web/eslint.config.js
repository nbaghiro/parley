import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import { defineConfig, globalIgnores } from "eslint/config";
import globals from "globals";
import tseslint from "typescript-eslint";

// The hooks preset leaves a few rules at "warn"; here every rule is an error.
const hooksRules = Object.fromEntries(
    Object.keys(reactHooks.configs.recommended.rules).map((name) => [name, "error"]),
);

export default defineConfig(
    globalIgnores([
        "dist",
        "node_modules",
        "coverage",
        "playwright-report",
        "test-results",
        "src/lib/api/schema.d.ts",
    ]),
    {
        files: ["**/*.{ts,tsx,js,mjs}"],
        extends: [
            js.configs.recommended,
            tseslint.configs.strictTypeChecked,
            tseslint.configs.stylisticTypeChecked,
        ],
        linterOptions: { noInlineConfig: true, reportUnusedDisableDirectives: "error" },
        languageOptions: {
            ecmaVersion: 2023,
            globals: globals.browser,
            parserOptions: {
                projectService: {
                    allowDefaultProject: ["eslint.config.js", "scripts/*.mjs"],
                    defaultProject: "tsconfig.node.json",
                },
                tsconfigRootDir: import.meta.dirname,
            },
        },
        plugins: {
            "react-hooks": reactHooks,
            "react-refresh": reactRefresh,
        },
        rules: {
            ...hooksRules,
            "react-refresh/only-export-components": ["error", { allowConstantExport: true }],
            "@typescript-eslint/consistent-type-imports": "error",
            "@typescript-eslint/consistent-type-assertions": ["error", { assertionStyle: "never" }],
            "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
        },
    },
    {
        files: [
            "vite.config.ts",
            "playwright.config.ts",
            "eslint.config.js",
            "scripts/*.mjs",
            "e2e/**/*.ts",
        ],
        languageOptions: { globals: globals.node },
    },
);
