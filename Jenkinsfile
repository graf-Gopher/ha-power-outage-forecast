// The required check of this repository. Runs on every push and PR on dev-order's agent: a secret scan over the full
// history, the pre-commit hooks (ruff, mypy and the file checks), pytest with coverage in a pinned Python container,
// the same tests on Home Assistant 2026.12.0 (temporary, ci/compat.sh),
// ESLint and the Playwright tests of the Lovelace card in a pinned Playwright container, the code scanners, then SonarQube's analysis, whose quality gate decides the build (UNSTABLE while SonarQube is
// down). A failed build's console goes to VictoriaLogs (consoleLogs of the `ci` library of graf-Gopher/dev-automation).
// GitHub Actions runs only the HACS and hassfest validations.
@Library('ci') _

pipeline {
  agent { label 'docker' }
  options {
    disableConcurrentBuilds(abortPrevious: true)
    timeout(time: 40, unit: 'MINUTES')
  }
  environment {
    // Python must match .python-version; uv must match AGENT-NOTES.md. Images are pinned by digest.
    PYTHON_IMAGE = 'python:3.14.11-bookworm@sha256:79db614891363dab29381bf6fd091cad93450a35e6dc2305465e327d7796bb0d'
    UV_VERSION = '0.13.16'
    // Playwright's image carries Node and Chromium; its version must match @playwright/test in package-lock.json.
    PLAYWRIGHT_IMAGE = 'mcr.microsoft.com/playwright:v1.66.0-noble@sha256:34fd38488e4367bb217f88795119f8f07eb2822ee8684d7f24d3430945319bbe'
    SEMGREP_IMAGE = 'semgrep/semgrep:1.186.0@sha256:6e1b04340e60e910fbb4ddbf3c857ab0918f064417ad5ac530014ccb3cf8c8f1'
    TRIVY_IMAGE = 'aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
    OSV_SCANNER_IMAGE = 'ghcr.io/google/osv-scanner:v2.7.1@sha256:a70ffffc2bfd33482953e5d6b64c6fcdb30239717a07b0f0d3ab2859ce3e4cde'
  }
  stages {
    stage('Security Scans') {
      steps {
        sh 'gitleaks git --config .gitleaks.toml --redact --verbose --no-banner --no-color .'
      }
    }
    // Fails when the repository carries agent standards: .agents/core/, .agent-standards.yml, or any entry under
    // .claude/skills/ or .agents/skills/ (the same check as ciPipeline of the `ci` library).
    stage('Copied agent standards') {
      steps {
        sh '''
          found=$( { ls -d .agents/core .agent-standards.yml 2>/dev/null || true; find .claude/skills .agents/skills -mindepth 1 -maxdepth 1 2>/dev/null || true; } )
          if [ -n "$found" ]; then
            echo "Copied agent standards found; a project keeps no copy of them:"
            echo "$found" | sed 's/^/  /'
            echo "Remove them with scripts/clean-project.py from ute-workspace/agent-standards."
            exit 1
          fi
        '''
      }
    }
    stage('Lint and Test') {
      steps {
        sh 'rm -rf reports coverage.xml && mkdir reports'
        // The container runs as root; the script gives the workspace back to the agent's user whatever the outcome.
        sh '''
          docker run --rm -v "$PWD:/src" -w /src -e CI=true -e HOME=/tmp -e UV_VERSION -e OWNER="$(id -u):$(id -g)" \
            "$PYTHON_IMAGE" sh ci/build.sh
        '''
      }
      post {
        always {
          junit testResults: 'reports/junit.xml', allowEmptyResults: false
        }
      }
    }
    // TEMPORARY (owner decision 2026-12-16): the full test suite on Home Assistant 2026.12.0, kept only while the
    // owner still runs 2026.12.0; see ci/compat.sh for how to remove it. No coverage: SonarQube uses the 2026.12.2 run.
    stage('HA 2026.12.0') {
      steps {
        sh '''
          docker run --rm -v "$PWD:/src" -w /src -e CI=true -e HOME=/tmp -e UV_VERSION -e OWNER="$(id -u):$(id -g)" \
            "$PYTHON_IMAGE" sh ci/compat.sh
        '''
      }
      post {
        always {
          junit testResults: 'reports/junit-ha-2026.12.0.xml', allowEmptyResults: false
        }
      }
    }
    // The card: npm ci, ESLint, Playwright against the synthetic harness (never a live Home Assistant). Writes
    // coverage/lcov.info for SonarQube and the README screenshots in test-results/screenshots.
    stage('Frontend') {
      steps {
        sh 'rm -rf coverage test-results'
        sh '''
          docker run --rm --shm-size=1g -v "$PWD:/src" -w /src -e CI=true -e HOME=/tmp -e OWNER="$(id -u):$(id -g)" \
            "$PLAYWRIGHT_IMAGE" sh ci/frontend.sh
        '''
      }
      post {
        always {
          junit testResults: 'reports/frontend-junit.xml', allowEmptyResults: false
          archiveArtifacts artifacts: 'test-results/screenshots/*.png', allowEmptyArchive: true
        }
      }
    }
    stage('Code Scans') {
      steps {
        script {
          parallel(
            semgrep: {
              sh 'docker run --rm -v "$PWD:/src" -w /src "$SEMGREP_IMAGE" semgrep scan --metrics=off --config p/python --config p/javascript --exclude .venv --exclude node_modules --sarif --output reports/semgrep.sarif'
            },
            trivy: {
              sh 'docker run --rm -v "$PWD:/src" -w /src "$TRIVY_IMAGE" fs --scanners vuln,misconfig --skip-dirs .venv --skip-dirs node_modules --format sarif --output reports/trivy.sarif .'
            },
            osv: {
              // osv-scanner exits 1 when it finds vulnerabilities (the quality gate decides) and writes absolute URIs.
              sh '''
                rc=0
                docker run --rm -v "$PWD:/src" -w /src "$OSV_SCANNER_IMAGE" scan source --format sarif --output-file reports/osv.sarif --lockfile uv.lock --lockfile package-lock.json || rc=$?
                [ "$rc" -le 1 ]
                sed -i 's#file:///src/##g' reports/osv.sarif
              '''
            }
          )
        }
      }
    }
    stage('SonarQube') {
      steps {
        script {
          def analyzed = false
          withSonarQubeEnv('SonarQube') {
            // SonarQube runs on dev-order, which is off outside working hours.
            if (sh(script: 'curl -fsS --max-time 10 "$SONAR_HOST_URL/api/system/status" | grep -q \'"status":"UP"\'', returnStatus: true) == 0) {
              // Branch names reach the scanner as quoted shell variables.
              sh '''
                if [ -n "${CHANGE_ID:-}" ]; then
                  set -- -Dsonar.pullrequest.key="$CHANGE_ID" -Dsonar.pullrequest.branch="$CHANGE_BRANCH" -Dsonar.pullrequest.base="$CHANGE_TARGET"
                else
                  set -- -Dsonar.branch.name="$BRANCH_NAME"
                fi
                sonar-scanner "$@"
              '''
              analyzed = true
            } else {
              unstable('SonarQube is unavailable: analysis skipped')
            }
          }
          if (analyzed) {
            // SonarQube's webhook (signed with sonarqube-webhook-secret) reports the gate.
            timeout(time: 5, unit: 'MINUTES') {
              waitForQualityGate abortPipeline: true
            }
          }
        }
      }
    }
  }
  post {
    failure {
      consoleLogs()
    }
  }
}
