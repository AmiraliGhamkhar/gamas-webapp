import { Link, useLocation } from "react-router-dom";

export function HomePage() {
  const english = useLocation().pathname === "/en";
  return (
    <>
      <section className="site-container hero-grid">
        <div className="hero-copy">
          <span className="eyebrow"><span className="eyebrow-dot" />{english ? "A considered space for learning" : "گاماس · همراه مسیر یادگیری شما"}</span>
          <h1>{english ? <>From lectures to <em>lasting knowledge.</em></> : <>از جلسهٔ درس تا <em>یادگیری عمیق‌تر.</em></>}</h1>
          <p>{english ? "A thoughtful vision for turning learning materials into organized study resources, while keeping the student in control." : "گاماس برای نظم دادن به محتوای آموزشی و ساده‌تر کردن مسیر مطالعه طراحی شده است؛ از متن درس تا مرور آموخته‌ها."}</p>
          <div className="hero-actions"><Link className="site-button" to="/features">{english ? "Explore the vision" : "آشنایی با امکانات"} <span aria-hidden="true">←</span></Link><Link className="site-button secondary" to="/blog">{english ? "Read the journal" : "مجله آموزشی"}</Link></div>
          <p className="availability-note">{english ? "The standalone web workspace is available — create an account to begin." : "نسخهٔ مستقل وب گاماس در دسترس است؛ از «ایجاد حساب» شروع کنید."}</p>
        </div>
        <div className="hero-visual" aria-label={english ? "Illustration of the intended workflow" : "نمایی مفهومی از مسیر مطالعه"}>
          <div className="visual-top"><span className="visual-dots"><i /><i /><i /></span><span dir="ltr">GAMAS / LEARNING WORKSPACE</span></div>
          <div className="visual-body">
            <div className="visual-label"><span>{english ? "A more focused workflow" : "مسیر مطالعه، در یک نگاه"}</span><span dir="ltr">01 — 03</span></div>
            <div className="visual-wave" aria-hidden="true">{[26,48,68,42,82,54,92,64,38,72,45,84,60,38,66,32,48,22].map((height, i) => <i key={i} style={{ height: `${height}%` }} />)}</div>
            <div className="visual-document"><div className="document-top"><span>{english ? "Your learning materials" : "محتوای آموزشی شما"}</span><span dir="ltr">GAMAS</span></div><span className="document-rule long" /><span className="document-rule" /><span className="document-rule medium" /><div className="document-bottom"><span>{english ? "Study" : "مطالعه"}</span><span>{english ? "Review" : "مرور"}</span><span>{english ? "Organize" : "نظم‌دهی"}</span></div></div>
          </div>
          <div className="visual-foot"><span>{english ? "Conceptual illustration" : "تصویر مفهومی · نمای محصول"}</span><span dir="ltr">GAMAS / 01</span></div>
        </div>
      </section>
      <section className="site-container editorial-strip"><div><span className="section-number" dir="ltr">01 / THE IDEA</span><h2>{english ? "A clearer path from information to insight." : "مسیر روشن‌تر از اطلاعات تا یادگیری"}</h2></div><p>{english ? "Built around the rhythm of studying: collect, organize, and revisit. Explore the design and the work still ahead." : "گردآوری، نظم‌دهی و مرور؛ سه گام ساده برای همراهی با شیوه واقعی مطالعه. با چشم‌انداز محصول و مسیر پیش روی آن آشنا شوید."}</p><Link className="text-link" to="/features">{english ? "Explore features" : "مشاهده امکانات"} ←</Link></section>
      <section className="journal-band"><div className="site-container journal-inner"><div><span className="section-number" dir="ltr">02 / THE JOURNAL</span><h2>{english ? "Notes for curious minds." : "مجله‌ای برای ذهن‌های کنجکاو"}</h2></div><Link className="site-button light" to="/blog">{english ? "Visit the journal" : "رفتن به مجله"} ←</Link></div></section>
    </>
  );
}
