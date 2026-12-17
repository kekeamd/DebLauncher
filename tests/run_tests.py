#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Lance tous les tests de DebLauncher.

Le lanceur refuse les tests sautés, les échecs attendus et toute erreur.
"""

import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    sys.path.insert(0, TESTS_DIR)
    suite = unittest.defaultTestLoader.discover(TESTS_DIR, pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=1)
    result = runner.run(suite)
    skipped = list(result.skipped)
    expected_failures = list(result.expectedFailures)
    if skipped:
        print(
            "Tests sautés refusés : %s"
            % ", ".join(test.id() for test, _reason in skipped)
        )
    if expected_failures:
        print(
            "Échecs attendus refusés : %s"
            % ", ".join(test.id() for test, _error in expected_failures)
        )
    no_tests = result.testsRun == 0
    if no_tests:
        print("Aucun test découvert.")
    success = (
        result.wasSuccessful()
        and not skipped
        and not expected_failures
        and not no_tests
    )
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
