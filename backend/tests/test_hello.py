import anyio
from mcp import Client

from api.server import build_server


def test_hello_tool_is_listed_and_greets():
    async def scenario():
        async with Client(build_server()) as client:
            tools = await client.list_tools()
            result = await client.call_tool("hello", {"name": "Ada"})
        return [tool.name for tool in tools.tools], result

    names, result = anyio.run(scenario)

    assert names == ["hello"]
    assert not result.is_error
    assert result.content[0].text.startswith("Hello, Ada!")
