import subprocess

import pytest

from app.core.exceptions import ResourceNotFound, ValidationError
from app.repository.github import github_url
from app.repository.index import RepositoryIndex
from app.tools.repository_tools import RepositoryTools


@pytest.fixture
def repo(tmp_path):
    def run(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    run("init")
    (tmp_path / "main.py").write_text("class Service:\n    def authenticate(self):\n        pass\n")
    (tmp_path / ".env").write_text("SECRET=private")
    (tmp_path / "binary.dat").write_bytes(b"\x00abc")
    (tmp_path / "huge.txt").write_bytes(b"x" * 256001)
    (tmp_path / "link").symlink_to("/etc/passwd")
    (tmp_path / "broken.py").write_text("def broken(")
    run("add", ".")
    run("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "fixture")
    return tmp_path


@pytest.mark.parametrize("url", ["http://github.com/a/b", "https://github.com.evil/a/b",
                                 "https://github.com/a/b?x=1", "file:///etc/passwd",
                                 "https://user@github.com/a/b", "https://github.com/a/.."])
def test_reject_url(url):
    with pytest.raises(ValidationError):
        github_url(url)


def test_normalize():
    assert github_url("https://github.com/a/b.git") == "https://github.com/a/b.git"


def test_index(repo):
    index = RepositoryIndex(repo)
    assert set(index.files) == {"main.py", "binary.dat", "broken.py"}
    assert index.files["main.py"].language == "Python"
    assert len(index.commit) == 40
    assert [s.name for s in index.symbols("main.py")] == ["Service", "authenticate"]
    assert index.symbols("broken.py") == []
    assert index.search("AUTHENTICATE")[0].line == 2
    assert index.search("missing") == []
    with pytest.raises(ValidationError):
        index.read("binary.dat")
    with pytest.raises(ValidationError):
        index.search("")


@pytest.mark.parametrize("path", ["../main.py", "/etc/passwd", ".env", "link", "huge.txt"])
def test_restricted_paths(repo, path):
    with pytest.raises(ResourceNotFound):
        RepositoryIndex(repo).read(path)


def test_snapshot_and_tools(repo):
    index = RepositoryIndex(repo)
    (repo / "main.py").write_text("changed")
    tools = RepositoryTools(index)
    assert "authenticate" in tools.read_file("main.py")
    assert tools.search_code("authenticate")[0]["path"] == "main.py"
    assert "main.py" in tools.list_files()
    assert len(tools.list_symbols("main.py")) == 2
