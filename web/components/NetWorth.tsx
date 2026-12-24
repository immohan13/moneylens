import { Fragment } from "react";
import type { Loan, NetWorth } from "@/lib/data";
import { inrBig, inrWords, money, moneyBig, pct, signedMoney, tone } from "@/lib/format";

export const HOME_TAB = "Home";
export const NET_WORTH_TAB = "Net worth";

const COST_LABEL: Record<string, string> = { mortgage: "Mortgage (P&I)", hoa: "HOA", property_tax: "Property tax" };

function Stat({ label, value, cls = "", sub }: { label: string; value: string; cls?: string; sub?: string }) {
  return (
    <div className="card stat">
      <div className="label">{label}</div>
      <div className={`value ${cls}`}>{value}</div>
      {sub && <div className="small muted">{sub}</div>}
    </div>
  );
}

function LoanCard({ loan }: { loan: Loan }) {
  const progress = loan.principal_paid / loan.original_amount;
  return (
    <div className="card">
      <h2>{loan.name}</h2>
      <div className="range-track" title={`${(progress * 100).toFixed(1)}% of principal repaid`}>
        <div className="range-fill" style={{ width: `${progress * 100}%` }} />
      </div>
      <p className="small muted">
        {(progress * 100).toFixed(1)}% of principal repaid · {loan.payments_made} of {loan.term_months} payments made · payoff {loan.payoff}
      </p>
      <dl className="kv">
        <dt>Balance (as of {loan.balance_as_of})</dt>
        <dd className="down">{money(loan.balance)}</dd>
        <dt>Original amount</dt>
        <dd>{money(loan.original_amount)}</dd>
        <dt>Rate</dt>
        <dd>{loan.rate_pct}% APR</dd>
        <dt>Monthly payment</dt>
        <dd>{money(loan.payment)}</dd>
        <dt>Principal paid to date</dt>
        <dd className="up">{money(loan.principal_paid)}</dd>
        <dt>Interest paid to date{loan.interest_exact ? "" : " (est.)"}</dt>
        <dd className="down">{money(loan.interest_paid)}</dd>
        <dt>Total paid to date</dt>
        <dd>{money(loan.total_paid)}</dd>
        {loan.extra_principal > 0 && (
          <>
            <dt>Extra principal vs schedule</dt>
            <dd className="up">{money(loan.extra_principal)}</dd>
          </>
        )}
        <dt>Remaining payments</dt>
        <dd>{loan.remaining_payments}</dd>
      </dl>
      {!loan.interest_exact && (
        <p className="small muted">
          Interest is estimated: the balance is below the original schedule (extra principal paid), and the exact timing of those payments isn&apos;t known.
        </p>
      )}
    </div>
  );
}

export function HomeView({ nw }: { nw: NetWorth }) {
  const h = nw.home!;
  const mortgage = nw.loans.find((l) => l.id === h.mortgage);
  return (
    <>
      <div className="grid cards">
        <Stat label="Estimated value" value={moneyBig(h.value)} sub={h.estimates.map((e) => `${e.source} ${moneyBig(e.value)}`).join(" · ")} />
        <Stat label="Change since purchase" value={signedMoney(h.change_since_purchase)} cls={tone(h.change_since_purchase)} sub={`${pct((h.change_since_purchase / h.purchase_price) * 100)} vs ${moneyBig(h.purchase_price)}`} />
        <Stat label="Home equity" value={moneyBig(h.equity)} sub={`${moneyBig(h.equity_at_purchase_price)} at purchase price`} />
        <Stat label="Monthly cost" value={money(h.monthly_total)} />
      </div>
      <div className="grid two">
        <div>{mortgage && <LoanCard loan={mortgage} />}</div>
        <div>
          <div className="card">
            <h2>{h.name}</h2>
            <dl className="kv">
              <dt>Purchased</dt>
              <dd>{h.purchase_date}</dd>
              <dt>Purchase price</dt>
              <dd>{money(h.purchase_price)}</dd>
              <dt>Down payment</dt>
              <dd>{money(h.down_payment)} ({((h.down_payment / h.purchase_price) * 100).toFixed(0)}%)</dd>
              {h.estimates.map((e) => (
                <Fragment key={e.source}>
                  <dt>{e.source} estimate ({e.as_of})</dt>
                  <dd>{money(e.value)}</dd>
                </Fragment>
              ))}
            </dl>
          </div>
          <div className="card">
            <h2>Monthly cost</h2>
            <dl className="kv">
              {Object.entries(h.monthly_costs).map(([k, v]) => (
                <Fragment key={k}>
                  <dt>{COST_LABEL[k] ?? k}</dt>
                  <dd>{money(v)}</dd>
                </Fragment>
              ))}
              <dt>
                <b>Total</b>
              </dt>
              <dd>
                <b>{money(h.monthly_total)}</b>
              </dd>
            </dl>
            <p className="small muted">Excludes insurance, utilities and maintenance. Update values in personal.yaml.</p>
          </div>
        </div>
      </div>
    </>
  );
}

export function NetWorthView({ nw, investments, usdInr }: { nw: NetWorth; investments: number; usdInr: number }) {
  const assets = investments + nw.assets;
  const net = assets - nw.liabilities;
  const totalInterest = nw.loans.reduce((a, l) => a + l.interest_paid, 0);
  const stats = [
    { label: "Net worth", usd: net, cls: tone(net) },
    { label: "Total assets", usd: assets, cls: "up" },
    { label: "Total liabilities", usd: nw.liabilities, cls: "down" },
    { label: "Interest paid to date", usd: totalInterest, cls: "down", sub: "all loans" },
  ];
  return (
    <>
      <div className="grid cards">
        {stats.map((s) => (
          <Stat key={s.label} label={s.label} value={moneyBig(s.usd)} cls={s.cls} sub={s.sub} />
        ))}
      </div>
      <div className="grid cards">
        {stats.map((s) => (
          <Stat key={s.label} label={`${s.label} (INR)`} value={inrBig(s.usd * usdInr)} cls={s.cls} sub={[inrWords(s.usd * usdInr), s.sub].filter(Boolean).join(" · ")} />
        ))}
      </div>
      <div className="grid two">
        <div className="card">
          <h2>Assets</h2>
          <table className="static">
            <tbody>
              <tr><td>Investments (all portfolio tabs)</td><td>{moneyBig(investments)}</td></tr>
              {nw.home && <tr><td>{nw.home.name}</td><td>{moneyBig(nw.home.value)}</td></tr>}
              {nw.vehicles.map((v) => (
                <tr key={v.name}>
                  <td>
                    {v.name}
                    <div className="name">bought {moneyBig(v.purchase_price)} · est. {(nw.depreciation_per_year * 100).toFixed(0)}%/yr depreciation</div>
                  </td>
                  <td>{moneyBig(v.value)}</td>
                </tr>
              ))}
              <tr><td><b>Total</b></td><td className="up"><b>{moneyBig(assets)}</b></td></tr>
            </tbody>
          </table>
        </div>
        <div className="card">
          <h2>Liabilities</h2>
          <table className="static">
            <tbody>
              {nw.loans.map((l) => (
                <tr key={l.id}>
                  <td>
                    {l.name}
                    <div className="name">{l.rate_pct}% · {money(l.payment)}/mo · payoff {l.payoff}</div>
                  </td>
                  <td className="down">{moneyBig(l.balance)}</td>
                </tr>
              ))}
              <tr><td><b>Total</b></td><td className="down"><b>{moneyBig(nw.liabilities)}</b></td></tr>
            </tbody>
          </table>
        </div>
      </div>
      <div className="grid two">
        {nw.loans.map((l) => (
          <LoanCard key={l.id} loan={l} />
        ))}
      </div>
    </>
  );
}
