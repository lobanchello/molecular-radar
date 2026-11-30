"""Verify relationship configuration without connecting to PostgreSQL."""

from sqlalchemy.orm import configure_mappers

from radar.db.models import Base


def test_relationships_are_bidirectional_and_async_safe():
    configure_mappers()
    mappers = list(Base.registry.mappers)
    expected_fk_count = sum(len(m.local_table.foreign_keys) for m in mappers)
    assert expected_fk_count == 44
    assert sum(len(m.relationships) for m in mappers) == 2 * expected_fk_count

    for mapper in mappers:
        for fk in mapper.local_table.foreign_keys:
            matches = [
                rel
                for rel in mapper.relationships
                if not rel.uselist
                and fk.parent in rel.local_columns
                and rel.mapper.local_table is fk.column.table
            ]
            assert len(matches) == 1, (mapper.class_.__name__, fk.parent.name)
            rel = matches[0]
            assert rel.lazy == "raise"
            assert rel.back_populates
            reverse = rel.mapper.relationships[rel.back_populates]
            assert reverse.uselist
            assert reverse.back_populates == rel.key
            assert reverse.mapper is mapper
            assert reverse.lazy == "raise"
            if fk.ondelete == "RESTRICT":
                assert reverse.passive_deletes == "all"
                assert "delete" not in reverse.cascade
                assert "delete-orphan" not in reverse.cascade
            elif fk.ondelete == "CASCADE":
                assert reverse.passive_deletes is True
                assert "delete-orphan" in reverse.cascade
