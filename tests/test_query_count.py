# pylint: disable=missing-module-docstring,missing-function-docstring
import asyncio

from sqlalchemy import text
from sqlalchemy.engine import Engine

from cyfronet_observability.query_count import QueryCounter


class TestQueryCounter:
    """The number of the SQL statements of a request."""

    @staticmethod
    def _run_queries(engine: Engine, number: int) -> None:
        with engine.begin() as connection:
            for _ in range(number):
                connection.execute(text("SELECT 1"))

    async def test_counts_the_statements_without_the_transaction(
        self, counter: QueryCounter, engine: Engine
    ) -> None:
        count = await counter.start({})
        self._run_queries(engine, 2)

        assert count == {"db_query_count": 2, "db_cached_query_count": 0}

    async def test_counts_the_statements_of_a_thread(
        self, counter: QueryCounter, engine: Engine
    ) -> None:
        count = await counter.start({})
        await asyncio.to_thread(self._run_queries, engine, 3)

        assert count["db_query_count"] == 3

    async def test_each_request_has_its_own_count(
        self, counter: QueryCounter, engine: Engine
    ) -> None:
        async def request(number: int) -> int:
            count = await counter.start({})
            await asyncio.sleep(0)
            self._run_queries(engine, number)
            return count["db_query_count"]

        assert await asyncio.gather(request(1), request(4)) == [1, 4]

    def test_a_statement_out_of_a_request_is_permitted(
        self, engine: Engine
    ) -> None:
        self._run_queries(engine, 1)
