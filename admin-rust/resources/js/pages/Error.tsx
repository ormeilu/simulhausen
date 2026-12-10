import { serverMessage, t } from '@/i18n';
import LanguagePicker from '@/components/LanguagePicker';
import { Button, Heading, Text } from '@fluxui-dev/react';
import { Head } from '@inertiajs/react';

export default function ErrorPage({ error }: { error: { status: number; message: string } }) {
    return (
        <main className="grid min-h-dvh place-content-center bg-zinc-50 px-6 text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
            <div className="absolute end-4 top-4">
                <LanguagePicker />
            </div>
            <Head title={String(error.status)} />
            <div className="max-w-md space-y-4">
                <Heading level={1} size="xl">
                    {t('Request failed · {status}', { status: error.status })}
                </Heading>
                <Text>{serverMessage(error.message)}</Text>
                <Button href="/projects">{t('Return to projects')}</Button>
            </div>
        </main>
    );
}
