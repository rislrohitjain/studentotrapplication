import { HttpErrorResponse, HttpInterceptorFn, HttpResponse } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, map, tap, throwError } from 'rxjs';
import { isVercelHosted, resolveApiUrl, rewriteApiUrlsDeep } from './api-config';
import { AuthService } from './auth.service';
import { DevTelemetryService } from './dev-telemetry.service';

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const telemetry = inject(DevTelemetryService);
  const token = auth.token();
  const isApi = req.url.startsWith('/api');
  const nextUrl = resolveApiUrl(req.url);

  let nextReq = req;
  if (nextUrl !== req.url || (token && isApi)) {
    nextReq = req.clone({
      url: nextUrl,
      ...(token && isApi ? { setHeaders: { Authorization: `Bearer ${token}` } } : {}),
    });
  }

  const shouldTrack = isApi && !req.url.includes('/demo-debug-feed');
  const trackHandle = shouldTrack ? telemetry.startClientCall(req.method, req.url) : null;

  return next(nextReq).pipe(
    tap((event) => {
      if (trackHandle && event instanceof HttpResponse) {
        const srvMsRaw = event.headers.get('X-Process-Time-Ms');
        telemetry.finishClientCall(trackHandle, {
          status: event.status,
          serverMs: srvMsRaw ? Number(srvMsRaw) : null,
          traceId: event.headers.get('X-Trace-Id') || '',
          serverRuntime: event.headers.get('X-Server-Runtime') || 'FastAPI',
          redisMode: event.headers.get('X-Redis-Mode') || '',
          dbBackend: event.headers.get('X-DB-Backend') || '',
        });
      }
    }),
    catchError((err: unknown) => {
      if (trackHandle) {
        const httpErr = err instanceof HttpErrorResponse ? err : null;
        telemetry.finishClientCall(trackHandle, {
          status: httpErr?.status || 'ERROR',
          serverMs: httpErr?.headers?.get('X-Process-Time-Ms') ? Number(httpErr.headers.get('X-Process-Time-Ms')) : null,
          traceId: httpErr?.headers?.get('X-Trace-Id') || '',
        });
      }
      return throwError(() => err);
    }),
    map((event) => {
      if (isVercelHosted() && event instanceof HttpResponse && event.body && typeof event.body === 'object') {
        return event.clone({ body: rewriteApiUrlsDeep(event.body) });
      }
      return event;
    })
  );
};
