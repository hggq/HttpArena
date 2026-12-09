FROM php:8.6-cli AS extensions
RUN docker-php-ext-install pcntl

FROM php:8.6-cli
COPY --from=extensions /usr/local/lib/php/extensions/ /usr/local/lib/php/extensions/
COPY --from=extensions /usr/local/etc/php/conf.d/docker-php-ext-pcntl.ini /usr/local/etc/php/conf.d/
WORKDIR /app
ADD runtime.tar.gz ./
COPY server.php start.sh ./
EXPOSE 8080 8081
CMD ["bash", "start.sh"]
