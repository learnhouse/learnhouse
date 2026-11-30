import { createContext, useContext } from 'react';

export type RouteInfo = {
  /** Path of the page being rendered, e.g. `/platform/courses`. */
  pathname: string;
};

const RouteContext = createContext<RouteInfo>({ pathname: '/' });

export const RouteProvider = RouteContext.Provider;

export function useRoute(): RouteInfo {
  return useContext(RouteContext);
}
