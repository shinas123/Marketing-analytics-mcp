# Publish the MCP package

The manual release workflow runs from main. Merging a change does not publish a release.
Use a PyPI account with two-factor authentication. Protect the GitHub environment
named pypi and restrict deployment to main before publishing.

## First release

Open [PyPI publishing settings](https://pypi.org/manage/account/publishing/)
and add a pending GitHub publisher with these values.

| Field | Value |
| --- | --- |
| Project | shinas-marketing-analytics-mcp |
| Owner | shinas123 |
| Repository | Marketing-analytics-mcp |
| Workflow filename | publish.yml |
| Environment | pypi |

Check that the name is still available. PyPI creates the project on first
successful publication. No PyPI API token is needed in GitHub.

## Each release

1. Verify the version in pyproject.toml has never been published. Review the
   main branch tests and confirm the code is ready for public distribution.
2. Open [Publish MCP to PyPI](https://github.com/shinas123/Marketing-analytics-mcp/actions/workflows/publish.yml).
   Choose Run workflow on main and enter the exact version, initially 0.1.0.
3. Review the build and approve deployment if configured. Check both the wheel
   and source distribution on PyPI after the run completes.

The package contains the MCP server. The PDF generator and scheduling scripts
stay in the source repository.
