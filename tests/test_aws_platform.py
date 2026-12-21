"""The AWS move (deploy/aws-platform): the settings file the server writes from SSM keeps every value as written."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent.parent / "deploy" / "aws-platform"


def env_of(params):
    return subprocess.run([sys.executable, str(HERE / "vajra_env.py")], input=json.dumps(params), text=True,
                          capture_output=True)


def test_values_are_single_quoted_so_compose_takes_them_as_written():
    r = env_of([["/vajra/env/AGENTCOLLAB_PLATFORM_KEY", "k$HOME#1"],
                ["/vajra/env/AGENTCOLLAB_GITHUB_APP_KEY", "-----BEGIN\\nXYZ\\n-----END"]])
    assert r.returncode == 0
    assert r.stdout.splitlines() == ["AGENTCOLLAB_PLATFORM_KEY='k$HOME#1'",
                                     "AGENTCOLLAB_GITHUB_APP_KEY='-----BEGIN\\nXYZ\\n-----END'"]


def test_a_value_that_cannot_be_quoted_safely_is_refused_by_name_never_shown():
    r = env_of([["/vajra/env/SECRET", "it's"]])
    assert r.returncode != 0 and "SECRET" in r.stderr and "it's" not in r.stderr


def test_the_migration_script_never_puts_the_database_address_on_a_command_line():
    script = (HERE / "migrate.sh").read_text()
    assert 'DBURL="$url" docker run --rm -e DBURL' in script and "pg_dump \"$url\"" not in script
