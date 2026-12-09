import { createBrowserRouter, Link, NavLink, Outlet, replace, useLoaderData } from "react-router";

import { getDemoDestination, isDemoSignedIn, signInDemoUser } from "./data/demo-session";
import { listVacancies } from "./data/vacancies";
import { ProfilePage } from "./profile/ProfilePage";
import { SignInPage } from "./SignInPage";

const pages = {
  profile: { path: "/profile", title: "Профиль" },
  vacancies: { path: "/vacancies", title: "Вакансии" },
  stats: { path: "/stats", title: "Статистика" },
};

function AppLayout() {
  return (
    <>
      <header className="app-header">
        <div className="header-content">
          <Link className="brand" to={pages.vacancies.path}>Kiko</Link>
          <nav aria-label="Разделы кабинета">
            {Object.values(pages).map(({ path, title }) => (
              <NavLink key={path} to={path}>{title}</NavLink>
            ))}
          </nav>
        </div>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}

function VacanciesPage() {
  const vacancies = useLoaderData<typeof listVacancies>();

  return (
    <>
      <h1>{pages.vacancies.title}</h1>
      <ul className="vacancy-list">
        {vacancies.map(({ id, title, company, location, source }) => (
          <li key={id}>
            <h2>{title}</h2>
            <p>{[company, location?.text, source].filter(Boolean).join(" · ")}</p>
          </li>
        ))}
      </ul>
    </>
  );
}

function NotFoundPage() {
  return (
    <>
      <h1>Страница не найдена</h1>
      <Link to={pages.vacancies.path}>К вакансиям</Link>
    </>
  );
}

function signInDestination(request: Request) {
  return getDemoDestination(new URL(request.url).searchParams.get("next"));
}

const cabinetLoading = <p role="status">Загрузка кабинета…</p>;

export const router = createBrowserRouter([
  {
    index: true,
    loader: () => replace(isDemoSignedIn() ? pages.vacancies.path : "/login"),
    hydrateFallbackElement: cabinetLoading,
  },
  {
    path: "/login",
    loader: ({ request }) => (isDemoSignedIn() ? replace(signInDestination(request)) : null),
    action: ({ request }) => {
      signInDemoUser();
      return replace(signInDestination(request));
    },
    element: <SignInPage />,
    hydrateFallbackElement: cabinetLoading,
  },
  {
    element: <AppLayout />,
    children: [
      {
        path: pages.profile.path,
        loader: () => (isDemoSignedIn() ? null : replace("/login?next=profile")),
        element: <ProfilePage />,
        hydrateFallbackElement: cabinetLoading,
      },
      {
        path: pages.vacancies.path,
        element: <VacanciesPage />,
        loader: listVacancies,
        hydrateFallbackElement: <p role="status">Загрузка вакансий…</p>,
      },
      { path: pages.stats.path, element: <h1>{pages.stats.title}</h1> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
