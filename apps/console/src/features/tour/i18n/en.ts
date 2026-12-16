/** English texts of the guided tour (`tour.*`). */
import type { tourDe } from "./de";
import type { Widen } from "../../../i18n";

export const tourEn: Widen<typeof tourDe> = {
  label: "Tour",
  start: "Start tour",
  progress: "Step {current} of {total}",
  back: "Back",
  next: "Next",
  skip: "Skip",
  finish: "Finish",
  keyboardHint: "Arrow keys: move · Esc: close",
  sections: {
    welcome: "Tour",
    builder: "Building apps",
    reviewer: "Reviewing",
    worksCouncil: "Works council",
    admin: "Administration",
  },
  steps: {
    welcome: {
      title: "Welcome to papaia Studio",
      body: "This is where you find, build and run small internal apps: forms, calculators, dashboards and assistants. Every app is inventoried, checked and reaches data only through the platform. This tour shows you around in a few steps.",
    },
    catalog: {
      title: "App catalog",
      body: "All apps you may use are listed here. Search by name, department or purpose and narrow the list with the filters.",
    },
    runApp: {
      title: "Running an app",
      body: "“Open” starts the app in a sealed-off area. The bar above it belongs to the platform: it shows who is responsible, how the app was checked and which data it uses. Apps never ask for your password.",
    },
    gateway: {
      title: "How your data stays protected",
      body: "Every data access of an app goes through the platform. On each call it checks your rights, the rights the app declared and the protection level of the data. An app never sees more than you do.",
    },
    myApps: {
      title: "My apps",
      body: "The apps you are responsible for, with their status, versions and usage.",
    },
    whyNot: {
      title: "Why can't I …?",
      body: "When something is blocked, this page explains the reason in plain words and what you can do, such as requesting access or taking a course.",
    },
    search: {
      title: "Get there fast",
      body: "Press {shortcut} to open the command palette and jump to any page or action.",
    },
    help: {
      title: "Help and your details",
      body: "The user menu holds your qualification, the data stored about you and this tour, in case you want to see it again.",
    },
    builderStart: {
      title: "What would you like to build?",
      body: "Describe your app in one sentence or pick a dashboard, form, checklist or list. Templates and starting with code are one level further down. An app just for yourself needs no review.",
    },
    builderWorkspace: {
      title: "Build with building blocks",
      body: "Building blocks and outline on the left, the preview with sample data in the middle, the settings of the selected building block on the right. Changes are saved automatically and can be undone.",
    },
    builderChecks: {
      title: "The traffic light",
      body: "The traffic light shows whether your app is ready to submit, what is still missing, or who has to approve it and why. It follows every saved change.",
    },
    builderAssistant: {
      title: "Build helper",
      body: "Describe what should change. The build helper rearranges the building blocks but never shares the app itself; every new data source shows up in the traffic light.",
    },
    builderSubmit: {
      title: "Submit the app",
      body: "Choose who should use the app. If it needs new data access or a wider reach, a second person reviews it before it appears in the catalog.",
    },
    inbox: {
      title: "My tasks",
      body: "Everything waiting for you as the second person in one list: reviews, emergency stop confirmations, proposals and requests. You decide on the linked page, never in the list.",
    },
    reviewQueue: {
      title: "Your reviews",
      body: "Apps waiting for your decision. You see which rights are added, the data sheet and the results of the automatic checks.",
    },
    fourEyes: {
      title: "Four-eyes principle",
      body: "While the platform's four-eyes principle is on, you decide only on other people's apps. While it is off, you may approve your own as well; the audit log marks that as a self-approval. The platform enforces this and records every decision with its reason.",
    },
    wcFeed: {
      title: "Works council overview",
      body: "New and changed apps that are presented to the works council, with their purpose, kinds of data and the deadline for objections.",
    },
    wcDigest: {
      title: "Reminder by mail",
      body: "If you like, you get a short mail now and then with what is pending. It never contains employee data.",
    },
    adminOverview: {
      title: "Overview",
      body: "The overview shows what needs attention: open reviews, security events and the inventory by risk tier.",
    },
    sizeProfile: {
      title: "Size profile",
      body: "The size profile fits the platform to your organisation. It picks matching rules and hides areas you do not need. The rules that protect data apply in every profile.",
    },
    killSwitch: {
      title: "Emergency stop",
      body: "In an emergency, stop an app, a version, an integration or a whole tenant here within seconds. People then see a notice instead of the app.",
    },
    done: {
      title: "You are all set",
      body: "You can start the tour again at any time from the user menu or the command palette.",
    },
  },
};
