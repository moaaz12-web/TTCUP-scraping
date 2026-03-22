# Database Schema

This project includes an Entity Relationship Diagram for the current Milestone 1 schema.

## ERD

![TTCup schema ERD](docs/schema.svg)

## Source

- Editable Graphviz source: [docs/schema.dot](/home/maaz/Desktop/ttcup/docs/schema.dot)
- Rendered SVG: [docs/schema.svg](/home/maaz/Desktop/ttcup/docs/schema.svg)

## Notes

- `matches.player1_id`, `matches.player2_id`, and `matches.winner_id` all reference `players.id`.
- `sets.match_id` cascades on delete from `matches`.
- `points.set_id` cascades on delete from `sets`.
- `points.winner_id` references `players.id`.
- The diagram reflects the current Alembic migration in [0001_create_core_schema.py](/home/maaz/Desktop/ttcup/alembic/versions/0001_create_core_schema.py).

## Regenerate

If you update the schema source file, regenerate the SVG with:

```bash
dot -Tsvg docs/schema.dot -o docs/schema.svg
```
