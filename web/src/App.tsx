// Scaffold only. The pipeline and the 2025 results are done; the interactive
// comparison comes next (see "What I'd improve next" in the README).
export default function App() {
  return (
    <main className="page">
      <h1>Connection Window</h1>
      <p className="lede">
        Is the cheaper fare worth the shorter connection?
      </p>
      <section className="status" role="status" aria-live="polite">
        <h2>Coming next</h2>
        <p>
          The 2025 arrival data and results are ready. The fare comparison
          will appear here next.
        </p>
      </section>
    </main>
  );
}
