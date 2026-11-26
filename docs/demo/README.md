# Fixture walkthrough

The recording follows a real browser session on the production React build. It uses the local parser and a private demo account backed by SQLite. All company names, prices and statements shown come from the synthetic fixture.

The 2-minute 52-second recording includes narration, English captions and eight chapters. [Play the walkthrough](walkthrough.mp4)

| Screen | What to look for |
| --- | --- |
| [Screening results](screen-results.png) | The profitable, low-debt, increasing-revenue query returns six companies on 20 November 2026. Each filter has an editable chip. |
| [Stock evidence](stock-evidence.png) | Aster Logic, FX01, meets all three criteria. The drawer shows the measured values, dates, and charts. |
| [Membership alert](membership-alert.png) | After the 23 November fixture update, FX07 enters the saved Quality Compounders screen. |

## Reproduce the sequence

1. Start the app with fixture day one. Open **Data health** to inspect the 40-security universe and its snapshot date.
2. In **Screener**, enter “Find profitable companies with low debt and increasing revenue.” Open **View assumptions** and **Screening funnel** to inspect the six matches.
3. Open **Aster Logic** for the evidence, then close the drawer and enter “Only Information Technology.” Three companies remain.
4. Ask “Why isn't FX07 in the list?” and open its evidence card. Its debt-to-equity ratio of 0.52 exceeds the 0.50 boundary by 4%.
5. Enter “Save this as Quality Compounders and alert me when a new stock qualifies.” Confirm the in-app alert, then open **Saved screens** to inspect its definition.
6. Publish fixture day two against the same database and refresh **Alerts**. FX07's debt-to-equity ratio falls to 0.48. Its entry appears in both the notification and the alert's event history.

For a local run, publish the second snapshot from the `backend` directory using the environment and database that serve the browser session.

```sh
python -m screener.data.etl.cli run publish --source fixture --day 2
```
