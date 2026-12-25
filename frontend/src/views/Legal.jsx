import { Link } from "../components/ui";

function Draft() {
  return (
    <p className="notice" data-testid="legal-draft">
      <span className="tag tag--mark">Draft</span> This page is a draft written to match how the software works. It has not been reviewed by a lawyer,
      and the owner’s name and contact details still need to be added before the site is offered to the public.
    </p>
  );
}

export function PrivacyPage() {
  return (
    <main id="main" className="screen screen--narrow">
      <div className="container legal">
        <h1 className="screen__title">Privacy notice</h1>
        <Draft />
        <h2>Who runs SmartBuyr</h2>
        <p>[To be completed by the owner: the name of the person or company responsible for this site, and an address for privacy questions.]</p>

        <h2>What is collected</h2>
        <ul>
          <li><b>Your email address</b>, when you sign in. It identifies your account and is where sign-in codes and alert emails are sent.</li>
          <li><b>Your watchlist and recently viewed products</b>: the product, its price at that moment and the time.</li>
          <li><b>Your alerts</b>: the product, the rule you chose, whether it has fired and when an email was sent.</li>
          <li><b>Store-link clicks</b>: the product, the store and the time, with your account id when you are signed in. No address of your device is stored with a click.</li>
          <li><b>Reviews</b> you write, with the name you give.</li>
          <li><b>Sign-in records</b>: a session that lasts up to 30 days, and a sign-in code that lasts 15 minutes. Both are stored only as scrambled values that cannot be read back.</li>
          <li><b>Request records</b>: the server logs each request’s time, path and result. To limit abuse it counts requests per network address for a few minutes; those counters delete themselves.</li>
        </ul>
        <p>SmartBuyr has no advertising trackers and no analytics scripts.</p>

        <h2>What stays in your browser</h2>
        <ul>
          <li>One cookie, <code>sb_session</code>, that keeps you signed in. Scripts cannot read it.</li>
          <li>Before you sign in, your watchlist and recently viewed products are kept in this browser’s storage. On your first sign-in they are copied into your account.</li>
        </ul>

        <h2>Who else receives data</h2>
        <ul>
          <li>The email service the owner has configured receives your address and the text of each email sent to you.</li>
          <li>If you choose Google sign-in, Google tells SmartBuyr your email address and whether it is verified.</li>
          <li>When you open a store through SmartBuyr, the store receives your visit, and the link may carry SmartBuyr’s affiliate tag. The store’s own privacy terms then apply.</li>
          <li>Product photographs load from the stores’ own servers, and the typeface loads from its font host, so those hosts see your device’s request.</li>
          <li>The hosting and database providers the owner uses store the data above on SmartBuyr’s behalf. [Owner: name them here.]</li>
        </ul>

        <h2>Your choices</h2>
        <ul>
          <li>Download everything held about your account from the <Link to={{ view: "account" }}>Account</Link> page.</li>
          <li>Delete your account there. Your watchlist, alerts and sessions are deleted at once; click counts remain without your account id.</li>
          <li>Delete an alert to stop its emails.</li>
        </ul>

        <h2>How long data is kept</h2>
        <p>Account data is kept until you delete the account. [Owner: state the retention period for logs and for accounts that are no longer used.]</p>
      </div>
    </main>
  );
}

export function TermsPage() {
  return (
    <main id="main" className="screen screen--narrow">
      <div className="container legal">
        <h1 className="screen__title">Terms of use</h1>
        <Draft />
        <h2>What SmartBuyr does</h2>
        <p>SmartBuyr records the prices of products on Amazon.in and Flipkart on a schedule, shows that record, and emails you when a rule you set is met.</p>

        <h2>Prices are a record, not an offer</h2>
        <ul>
          <li>Every price shown was recorded at the time printed beside it. The store may have changed it since.</li>
          <li>SmartBuyr does not sell anything. The price, stock, delivery and returns are the store’s, and the store’s page is the only authority.</li>
          <li>A scheduled check can fail or run late, so an alert may arrive late or not at all. Do not rely on one for a purchase that matters.</li>
          <li>The “Buy or wait” notes and the deal score describe past recorded prices. They are rules of thumb, not predictions or advice.</li>
        </ul>

        <h2>Affiliate links</h2>
        <p>Some links to stores are affiliate links, marked “Ad”. When you buy through one, SmartBuyr may earn a commission from the store at no extra cost to you. This does not change which prices are recorded or shown.</p>

        <h2>Your account</h2>
        <ul>
          <li>You sign in with an email address you control. Keep access to that mailbox safe: anyone who can read it can sign in.</li>
          <li>Do not use the service to overload it or the stores, or to collect its data in bulk.</li>
          <li>You can delete your account at any time from the <Link to={{ view: "account" }}>Account</Link> page.</li>
        </ul>

        <h2>Trademarks</h2>
        <p>Amazon and Flipkart are trademarks of their owners. SmartBuyr is not affiliated with or endorsed by them beyond the affiliate programmes named above.</p>

        <h2>Liability, governing law and contact</h2>
        <p>[To be completed by the owner with legal advice: limits of liability, the governing law and courts, how these terms change, and a contact address.]</p>

        <p>How data is handled is set out in the <Link to={{ view: "privacy" }}>privacy notice</Link>.</p>
      </div>
    </main>
  );
}
