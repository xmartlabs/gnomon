"""gnomon identity used by the local profile."""

REPO_URL = "https://github.com/xmartlabs/gnomon"
REPO_LABEL = "github.com/xmartlabs/gnomon"
BUILT_BY_URL = "https://xmartlabs.com"
BUILT_BY_LABEL = "Built by Xmartlabs"
CAPTION = ("My “how I work with AI agents” profile, computed 100% locally with gnomon. "
           "nothing uploaded. Run your own: https://github.com/xmartlabs/gnomon")

MARK_SVG = (
    '<svg class="gn-mark" viewBox="0 0 64 64" aria-hidden="true" '
    'xmlns="http://www.w3.org/2000/svg">'
    '<circle cx="28" cy="26" r="15" fill="none" stroke="var(--text-primary)" stroke-width="7"/>'
    '<path fill="var(--accent-mark)" d="M28 26V14.5A11.5 11.5 0 0 1 39.5 26z"/>'
    '<path d="M43 11v31c0 10-7 14-15 14-6 0-11-2-14-6" fill="none" stroke="var(--text-primary)" '
    'stroke-width="7" stroke-linecap="round"/>'
    '</svg>'
)

LOCK_SVG = (
    '<svg class="gn-lock" viewBox="0 0 24 24" width="14" height="14" fill="none" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true">'
    '<rect x="5" y="11" width="14" height="10" rx="1"></rect>'
    '<path d="M8 11V7a4 4 0 0 1 8 0v4"></path></svg>'
)

# Xmartlabs isotype (the brand's own pink square and white mark), shown small in the footer.
XMARTLABS_MARK_SVG = (
    '<svg class="gn-xl-mark" viewBox="0 0 30 33" width="14" height="15" aria-hidden="true" '
    'xmlns="http://www.w3.org/2000/svg">'
    '<rect width="29.9353" height="32.3625" fill="#EE1A64"/>'
    '<path d="M16.5599 10.6735L0 28.5762V32.3633H3.50306L20.063 14.8049V26.8548H24.8399V5.16504'
    'H4.77691V10.6735H16.5599Z" fill="#FFFFFF"/>'
    '</svg>'
)
