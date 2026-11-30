/**
 * English strings for the app users' side of the console (ADR-0063), see
 * `consumer.de.ts`.
 */
export const consumerEn = {
  assistantDraft: {
    opening: "Opening the draft from the chat …",
    title: "An assistant prepared “{name}” for you",
    sharing: "Needed later for sharing: {text}",
    private: "The app is created as a private draft. Only you see it until you share it and it passes review.",
    create: "Create draft",
  },
  browse: {
    sortRelevance: "Best matches",
    didYouMean: "Did you mean",
    searchTipsTitle: "Tips for finding an app",
    searchTips: {
      spelling: "Check the spelling or use a shorter word, for example “leave” instead of “leave requests”.",
      fewer: "Every search word must appear. Leave a word out if nothing is found.",
    },
  },
  frameUi: {
    automatedShort: "Language model",
  },
  favourites: {
    title: "Favourites",
    recentTitle: "Recently used",
    clearRecent: "Clear list",
    label: "Favourite",
    toggle: "Favourite: {app}",
    myDataTitle: "Favourite and recently used apps",
    myDataIntro: "Only you see these lists. They record which apps you starred or opened last, not when or how often. The people responsible for an app learn nothing about it.",
    myDataFavourites: "Favourites: {count}",
    myDataRecent: "Recently used: {count} (at most 8)",
  },
  device: {
    offline: {
      needsConnection: "Needs a connection",
      whatWorksTitle: "Without a network",
      appsNeedConnection: "Apps cannot be opened or reloaded without a connection. An app that is already open and allows it keeps new entries on this device.",
    },
  },
  reportNext: {
    title: "What happens now?",
    owners: "The people responsible for the app receive your report. They see that someone reported, not who.",
    security: "Because the app seems suspicious, the security team was informed as well.",
    access: "The people responsible check whether you can be given the missing access.",
    status: "Once the report has been dealt with, “My reports” shows it as resolved.",
    urgent: "If it is urgent, call the helpdesk and give the support code.",
    myReports: "View my reports",
  },
  myReports: {
    title: "My reports",
    intro: "Problems you sent with “Report problem” and where they stand. Only you see this list; your text is not shown here.",
    app: "App",
    category: "What it was about",
    sent: "Sent",
    status: "Status",
    supportCode: "Support code",
    open: "Being handled",
    resolved: "Resolved",
    appUnavailable: "App no longer available",
    emptyTitle: "No reports",
    empty: "You have not reported a problem yet. Every app has “Report problem” in the bar at the top.",
    toMyData: "Go to “My data”",
  },
};
