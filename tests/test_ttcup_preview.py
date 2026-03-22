from __future__ import annotations

from app.services.ttcup_preview import parse_ttcup_video_html


def test_parse_ttcup_video_html_extracts_tables_and_players() -> None:
    html = """
    <html>
      <head>
        <title>Sample TTCup Match</title>
        <meta name="description" content="Preview data" />
      </head>
      <body>
        <h1>Player One vs Player Two</h1>
        <a href="/players/player-one/">Player One</a>
        <a href="/players/player-two/">Player Two</a>
        <p>Start time 18:30 15.03.2026</p>
        <table>
          <thead>
            <tr><th>Set</th><th>Time</th><th>Score</th><th>Player</th></tr>
          </thead>
          <tbody>
            <tr><td>1</td><td>00:12</td><td>1:0</td><td>Player One</td></tr>
            <tr><td>1</td><td>00:28</td><td>1:1</td><td>Player Two</td></tr>
          </tbody>
        </table>
      </body>
    </html>
    """

    parsed = parse_ttcup_video_html(
        page_identifier="sample-page",
        source_url="https://ttcup.com/videos/sample-page/",
        html=html,
        http_status=200,
    )

    assert parsed.status == "ok"
    assert parsed.captcha_detected is False
    assert parsed.player_names == ["Player One", "Player Two"]
    assert parsed.score_candidates == ["1:0", "1:1"]
    assert parsed.date_candidates == ["18:30 15.03.2026"]
    assert parsed.tables[0].headers == ["Set", "Time", "Score", "Player"]
    assert parsed.tables[0].row_count == 2


def test_parse_ttcup_video_html_detects_captcha_pages() -> None:
    html = """
    <html>
      <head>
        <title>Open table tennis tournament TT-Cup. I'm not a robot</title>
      </head>
      <body>
        <form action="/captcha/?next=/videos/abc123/" novalidate>
          <script src="https://www.google.com/recaptcha/api.js"></script>
        </form>
      </body>
    </html>
    """

    parsed = parse_ttcup_video_html(
        page_identifier="abc123",
        source_url="https://ttcup.com/videos/abc123/",
        html=html,
        http_status=200,
    )

    assert parsed.status == "captcha"
    assert parsed.captcha_detected is True
    assert parsed.tables == []
