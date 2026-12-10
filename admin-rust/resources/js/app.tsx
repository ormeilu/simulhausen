import '../css/app.css';
import { FluxProvider, useInertiaErrors } from '@fluxui-dev/react/inertia';
import { createInertiaApp, router } from '@inertiajs/react';

import { createRoot, hydrateRoot } from 'react-dom/client';
import { getLocale, serverMessage } from '@/i18n';

function useLocalizedErrors() {
    const errors = useInertiaErrors();
    return Object.fromEntries(
        Object.entries(errors ?? {}).map(([field, value]) => [
            field,
            typeof value === 'string' ? serverMessage(value) : Array.isArray(value) ? value.map(serverMessage) : value,
        ]),
    );
}

void createInertiaApp({
    serverHead: true,
    progress: {
        color: '#4f46e5',
    },
    setup({ el, App, props }) {
        const app = (
            <FluxProvider appearance errors={useLocalizedErrors}>
                <App {...props} />
            </FluxProvider>
        );
        if (!el) return app;
        // The optional SSR service renders English. Hydrate only matching markup.
        if (el.hasAttribute('data-server-rendered') && getLocale() === 'en') hydrateRoot(el, app);
        else createRoot(el).render(app);
    },
});

if (import.meta.env.DEV && typeof document !== 'undefined') {
    document.addEventListener('laravel:restarted', (event) => {
        event.preventDefault();
        router.reload();
    });
}
