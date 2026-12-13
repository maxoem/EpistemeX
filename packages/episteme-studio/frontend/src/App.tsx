import React from "react";
import { RouterProvider } from "@tanstack/react-router";
import { studioRouter } from "./router/router";

export const App: React.FC = () => {
  return <RouterProvider router={studioRouter} />;
};

export default App;
