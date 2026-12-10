import LanguagePicker from '@/components/LanguagePicker';
import { Brand, Card, Heading, Text } from '@fluxui-dev/react';
import type { ReactNode } from 'react';

import ThemePicker from '@/components/ThemePicker';

interface Props {
    title: string;
    description: string;
    footer?: ReactNode;
    children: ReactNode;
}

export default function AuthLayout({ title, description, footer, children }: Props) {
    return (
        <div className="flex min-h-dvh flex-col items-center justify-center gap-6 bg-zinc-50 p-6 dark:bg-zinc-900">
            <div className="self-end absolute end-4 top-4 flex items-center gap-2">
                <LanguagePicker />
                <ThemePicker />
            </div>
            <Brand
                href="/"
                name="Simulhausen"
                logo={<span className="font-semibold">S</span>}
                logoClassName="bg-accent text-accent-foreground"
            />

            <main className="w-full max-w-sm">
                <Card size="lg">
                    <div className="mb-6 text-center">
                        <Heading size="xl" level={1}>
                            {title}
                        </Heading>
                        <Text className="mt-2">{description}</Text>
                    </div>

                    {children}
                </Card>

                {footer && <Text className="mt-6 text-center">{footer}</Text>}
            </main>
        </div>
    );
}
