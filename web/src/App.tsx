// Scaffold only. The interactive comparison and its visual design come after
// the first real BTS query exists (see README "First milestone").
export default function App() {
  return (
    <main className="page">
      <h1>Connection Window</h1>
      <p className="lede">
        Is the cheaper fare worth the shorter connection at ATL?
      </p>
      <section className="status" role="status" aria-live="polite">
        <h2>Data pending</h2>
        <p>
          Historical arrival data has not been loaded yet. Comparisons will
          appear here once the first BTS query is in place.
        </p>
      </section>
    </main>
  );
}
