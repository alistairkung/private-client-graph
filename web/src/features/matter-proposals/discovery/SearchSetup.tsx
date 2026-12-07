import { useState } from "react";
import { useLocale } from "../../../shared/locale";

export function SearchSetup({
  folder,
  label,
  start,
  fixedCollection = false,
}: {
  folder: string;
  label: string;
  fixedCollection?: boolean;
  start: (terms: string, first: string, last: string) => void;
}) {
  const { t } = useLocale();
  const [terms, setTerms] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const query = terms.trim();
  const canSearch = Boolean(query) && !(first && last && first > last);
  return (
    <form
      className="discovery-panel discovery-setup"
      onSubmit={(e) => {
        e.preventDefault();
        if (fixedCollection) start("", "", "");
        else if (canSearch) start(query, first, last);
      }}
    >
      <h2 className="intake-section-title">{t(fixedCollection ? "Find approved PDFs" : "Search Workspace")}</h2>
      <section className="discovery-locations">
        <h3>{t("Where you’re searching")}</h3>
        <dl className="discovery-scope">
          <div>
            <dt>{t("Drive folder")}</dt>
            <dd>{folder}</dd>
          </div>
          {!fixedCollection && <div>
            <dt>{t("Gmail label")}</dt>
            <dd>{label}</dd>
          </div>}
        </dl>
      </section>
      {fixedCollection ? <p className="discovery-caption">
        {t("Review the complete synthetic Drive folder before starting experimental analysis.")}
      </p> : <div className="discovery-search-fields">
        <label>
          {t("Matter or document")}
          <input
            type="search"
            placeholder={t("Search for a Matter or document")}
            required
            value={terms}
            maxLength={160}
            onChange={(e) => setTerms(e.target.value)}
          />
        </label>
        <details>
          <summary>{t("Gmail date range (optional)")}</summary>
          <div className="discovery-dates">
            <label>
              {t("Gmail from (UTC)")}
              <input
                type="date"
                value={first}
                max={last || undefined}
                onChange={(e) => setFirst(e.target.value)}
              />
            </label>
            <label>
              {t("Gmail through (UTC)")}
              <input
                type="date"
                value={last}
                min={first || undefined}
                onChange={(e) => setLast(e.target.value)}
              />
            </label>
          </div>
        </details>
        <p className="discovery-caption">
          {t(
            "Search up to 50 matching emails and PDFs in these locations. Emails are checked for leads as results arrive. Nothing is published until you approve.",
          )}
        </p>
      </div>}
      <button
        className="button primary"
        disabled={!fixedCollection && !canSearch}
      >
        {t(fixedCollection ? "Find approved PDFs" : "Search")}
      </button>
    </form>
  );
}
