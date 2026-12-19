"""One pydantic model per tool call, joined into a single union.

The JSON schema built from CALL is sent to the model runtime so every reply is one
valid tool call (constrained output).
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter


class ListTables(BaseModel):
    tool: Literal["list_tables"]


class DescribeTable(BaseModel):
    tool: Literal["describe_table"]
    table: str


class RunSql(BaseModel):
    tool: Literal["run_sql"]
    query: str


class FinalAnswer(BaseModel):
    tool: Literal["final_answer"]
    answer: str
    sql_used: list[str]


class CannotAnswer(BaseModel):
    tool: Literal["cannot_answer"]
    reason: str


Call = Annotated[
    ListTables | DescribeTable | RunSql | FinalAnswer | CannotAnswer,
    Field(discriminator="tool"),
]
CALL = TypeAdapter(Call)


def build_schema(tables: list[str]) -> dict:
    """JSON schema for one tool call, with describe_table limited to the real table names."""
    schema = CALL.json_schema()
    if tables:
        schema["$defs"]["DescribeTable"]["properties"]["table"] = {
            "type": "string",
            "enum": sorted(tables),
        }
    return schema
