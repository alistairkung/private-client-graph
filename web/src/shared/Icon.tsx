export function Icon({
  name,
}: {
  name:
    | "mail"
    | "lock"
    | "chevron"
    | "atlas"
    | "arrow"
    | "plus"
    | "person"
    | "file"
    | "close"
    | "menu"
    | "search"
    | "grip"
    | "documents"
    | "clock"
    | "handshake"
    | "network"
    | "file-search"
    | "people"
    | "review";
}) {
  const paths = {
    mail: "M3 5h18v14H3z M3 6l9 7 9-7",
    lock: "M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5zM12 14v3",
    chevron: "m9 6 6 6-6 6",
    atlas: "M4 4h6l2 3 2-3h6v16h-6l-2-3-2 3H4V4Zm8 3v10",
    arrow: "M5 12h14m-6-6 6 6-6 6",
    plus: "M12 5v14M5 12h14",
    person: "M5 20c0-8 14-8 14 0M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
    file: "M6 3h8l4 4v14H6V3Zm8 0v5h4M9 12h6m-6 4h6",
    close: "m6 6 12 12M6 18 18 6",
    menu: "M4 6h16M4 12h16M4 18h16",
    "documents": "M8 7V4h12v13h-3M4 7h12v13H4z M7 11h6m-6 4h6",
    "clock": "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18Zm0 4v5l-3 2",
    "handshake": "m2 10 3-5 4 2-3 6-4-3zm20 0-3-5-4 2 3 6 4-3zM9 7l2-1 4 1m-9 6 6 5a2 2 0 0 0 2 0l4-4-5-4-2 1a2 2 0 0 1-2-1l3-3m1 8 2 2",
    "network": "M12 7v4m-7 5v-4h14v4M12 2a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5ZM5 16a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5Zm14 0a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5Z",
    "file-search": "M8 9V3h8l4 4v14h-8m4-18v5h4M7.5 11a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7Zm2.5 6 3 3",
    "people": "M2.5 20v-1c0-5 12-5 12 0v1m2-5c3 .4 5 1.6 5 4v1M8.5 5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7Zm7.5.5a3 3 0 1 1 0 6",
    "review": "M12 3 4.5 6v5c0 4 2.5 7 7.5 10 5-3 7.5-6 7.5-10V6L12 3Zm-3 9 2 2 4-4",
    grip: "M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01",
    search: "m16 16 5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z",
  };
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
