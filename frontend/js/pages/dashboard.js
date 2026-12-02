
import { api } from '../api.js';
import { initShell } from '../layout.js';
import { emptyState, esc, geoSvg, icons, timeAgo, toast } from '../ui.js';

const content = document.getElementById('content');
const user = await initShell({ page: 'dashboard', title: 'Dashboard' });

// Initial loading skeleton
content.innerHTML = `
  <div class="panel hero" style="min-height:200px">
    <div class="hero-copy">
      <div class="skeleton" style="width:80px;height:16px"></div>
      <div class="skeleton" style="width:70%;height:28px"></div>
      <div class="skeleton" style="width:90%;height:14px"></div>
    </div>
    <div class="hero-art"></div>
  </div>

  <div class="section grid-3">
    ${Array.from(
      { length: 6 },
      () => `
        <div class="card">
          <div class="geo"></div>
          <div class="card-body">
            <div class="skeleton" style="width:50%;height:14px"></div>
          </div>
        </div>
      `
    ).join('')}
  </div>
`;

try {
  const dashboardData = await api('/api/dashboard');
  render(dashboardData);
} catch (err) {
  console.error('Dashboard loading error:', err);

  toast(err.message, 'error');

  content.innerHTML = `
    <div class="panel">
      ${emptyState({
        icon: 'alert-triangle',
        title: 'Dashboard could not load',
        text: err.message
      })}
    </div>
  `;

  icons();
}

// Statistics card
function statCard({ icon, art, title, sub, value }) {
  return `
    <div class="card">
      <div class="geo">
        <div class="geo-art">${geoSvg(art)}</div>
        <div class="geo-icon">
          <i data-lucide="${icon}"></i>
        </div>
      </div>

      <div class="card-body">
        <div>
          <div class="card-title">${esc(title)}</div>
          <div class="card-sub label">${esc(sub)}</div>
        </div>

        <div class="card-value">${esc(value)}</div>
      </div>
    </div>
  `;
}

// Activity row helper
function activityRow(title, sub, badge, time, href) {
  const tag = href ? 'a' : 'div';
  const link = href ? `href="${esc(href)}"` : '';

  return `
    <${tag} ${link} class="row">
      <div class="row-main">
        <div class="row-title">${esc(title)}</div>
        <div class="row-sub">${esc(sub)}</div>
      </div>

      <div class="row-meta">
        ${
          badge
            ? `<span class="badge">${esc(badge)}</span>`
            : ''
        }

        <span class="row-time">${esc(timeAgo(time))}</span>
      </div>
    </${tag}>
  `;
}

// List panel
function listPanel({ title, href, rows, empty }) {
  return `
    <div class="panel">
      <div class="panel-head">
        <span class="label" style="color:var(--ink)">
          ${esc(title)}
        </span>

        <a class="link-all" href="${href}">
          All <i data-lucide="arrow-right-circle"></i>
        </a>
      </div>

      ${rows.length ? rows.join('') : emptyState(empty)}
    </div>
  `;
}

// Main dashboard rendering
function render(d) {
  const s = d.stats;

  const firstName = user.name.split(' ')[0];

  const cta = d.company_profile.configured
    ? {
        href: '/customers',
        text: 'Add customers'
      }
    : {
        href: '/company',
        text: 'Configure company'
      };

  content.innerHTML = `
    <!-- Hero Section -->
    <div class="panel hero">
      <div class="hero-copy">
        <span class="badge">
          Workspace · ${esc(user.role)}
        </span>

        <h1 class="h-2xl">
          Understand the prospect before you sell.
        </h1>

        <p>
          Welcome, ${esc(firstName)}.
          Describe what ${esc(user.company_name)} sells,
          add prospects, and let research connect their
          business to your products.
        </p>

        <a class="btn" href="${cta.href}">
          ${cta.text}
          <i data-lucide="arrow-right"></i>
        </a>
      </div>

      <div class="hero-art">
        ${geoSvg('hero')}
      </div>
    </div>

    <!-- Overview Section -->
    <section class="section" aria-labelledby="overview-h">
      <div class="section-head">
        <div>
          <div class="title" id="overview-h">Overview</div>
          <div class="sub">Live counts for this workspace</div>
        </div>
      </div>

      <div class="grid-3">
        ${statCard({
          icon: 'users',
          art: 'grid',
          title: 'Customers',
          sub: 'Total added',
          value: s.total_customers
        })}

        ${statCard({
          icon: 'search',
          art: 'circles',
          title: 'Basic research',
          sub: 'Customers completed',
          value: s.basic_research_completed
        })}

        ${statCard({
          icon: 'layers',
          art: 'triangles',
          title: 'Detailed research',
          sub: 'Customers completed',
          value: s.detailed_research_completed
        })}

        ${statCard({
          icon: 'clock',
          art: 'circles',
          title: 'Pending research',
          sub: 'Queued or running',
          value: s.pending_research
        })}

        ${statCard({
          icon: 'send',
          art: 'triangles',
          title: 'Outreach',
          sub: 'Messages generated',
          value: s.outreach_generated
        })}

        ${statCard({
          icon: 'package',
          art: 'grid',
          title: 'Company profile',
          sub: `${d.company_profile.plans} subscription plans`,
          value: `${d.company_profile.products}`
        })}
      </div>
    </section>

    <!-- Workflow Section -->
    <section class="section" aria-labelledby="flow-h">
      <div class="section-head">
        <div>
          <div class="title" id="flow-h">Workflow</div>
          <div class="sub">Each step completes as data appears</div>
        </div>
      </div>

      <div class="panel workflow">
        ${d.workflow.map((w, i) => `
          <div class="step">
            <span class="label">
              Step ${i + 1}
            </span>

            <span class="step-name">
              ${esc(w.label)}
            </span>

            <span
              class="badge ${w.complete ? 'solid' : ''}"
              style="align-self:flex-start"
            >
              ${w.complete ? 'Done' : 'To do'}
            </span>
          </div>
        `).join('')}
      </div>
    </section>

    <!-- Recent Activity Section -->
    <section class="section split" aria-label="Recent activity">

      <!-- Recent Customers -->
      ${listPanel({
        title: 'Recent customers',
        href: '/customers',

        rows: d.recent.customers.map((c) =>
          activityRow(
            c.company_name,
            c.domain || 'No domain',
            c.reference,
            c.created_at,
            `/customers/${c.id}`
          )
        ),

        empty: {
          icon: 'users',
          title: 'No customers added yet',
          text: 'Prospects you add will appear here.',
          href: '/customers',
          cta: 'Go to customers'
        }
      })}

      <!-- Recent Research -->
      ${listPanel({
        title: 'Recent research',
        href: '/research',

        rows: d.recent.reports.map((r) =>
          activityRow(
            r.customer_name || 'Customer',
            `${r.research_type || 'research'} report`,
            r.status,
            r.created_at,
            r.customer_id
              ? `/customers/${r.customer_id}?report=${r.id}`
              : null
          )
        ),

        empty: {
          icon: 'file-search',
          title: 'No research reports available',
          text: 'Run research on a customer to create a report.'
        }
      })}

      <!-- Recent Outreach -->
      ${listPanel({
        title: 'Recent outreach',
        href: '/outreach',

        rows: d.recent.outreach.map((o) =>
          activityRow(
            o.customer_name || 'Customer',
            (o.message_type || 'message').replace(/_/g, ' '),
            o.status,
            o.created_at,
            null
          )
        ),

        empty: {
          icon: 'send',
          title: 'No outreach generated yet',
          text: 'Drafts you generate will appear here.'
        }
      })}

    </section>
  `;

  // Initialize Lucide icons after rendering
  icons();
}
